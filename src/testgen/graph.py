"""Graphes LangGraph des configurations D et E, en deux topologies à budget égal.

Superviseur (étoile) : chaque agent revient au superviseur. Le LLM du
superviseur n'est appelé qu'UNE fois par tour (il renvoie le Plan du tour) ;
ensuite le nœud superviseur suit le plan sans LLM.

    START -> superviseur -> {analyste | generateur | executeur | critique -> filtre} -> superviseur ... -> END

Chaîne linéaire : arêtes fixes, aucun superviseur LLM.

    START -> controle -> analyste -> generateur -> executeur -> critique -> filtre -> controle ... -> END

Dans les deux cas : acceptation par le filtre (code, règle 5), arrêt décidé par
le code (règle 6), recursion_limit comme garde-fou contre une boucle infinie.
"""

import time

from langgraph.graph import END, START, StateGraph

from testgen import config
from testgen.agents import analyste, critique, executeur, generateur, superviseur
from testgen.configurations import ResultatConfiguration, _completer
from testgen.execution import executer_suite
from testgen.filtre import EtatSuite, decider
from testgen.llm import Budget, BudgetEpuise, ErreurSortieLLM
from testgen.state import EtatGraphe
from testgen.tasks import Tache

PLAN_PAR_DEFAUT = ["analyste", "generateur", "executeur", "critique"]
RECURSION_LIMIT = 150


# --- Règle 6 : progrès et arrêt (code) ------------------------------------------------
def mesure(s: EtatGraphe) -> tuple[float, float]:
    return s["etat"].taux_branches(s["totaux"]), s["etat"].taux_mutation(s["totaux"])


def fin_de_tour(s: EtatGraphe) -> dict:
    """Bilan du tour qui vient de finir : progrès ou non par rapport à la meilleure suite."""
    m = mesure(s)
    meilleur = s.get("meilleur", (-1.0, -1.0))
    progres = m[0] > meilleur[0] or m[1] > meilleur[1]
    resume = (f"tour {s['tour']} : {len(s['etat'].acceptes)} tests acceptés, branches {m[0]:.0%}, "
              f"mutants {m[1]:.0%}, {'progrès' if progres else 'aucun progrès'}")
    return {
        "meilleur": (max(meilleur[0], m[0]), max(meilleur[1], m[1])),
        "sans_progres": 0 if progres else s.get("sans_progres", 0) + 1,
        "resume_precedent": resume,
        "historique": [{"evenement": "fin_de_tour", "tour": s["tour"], "branches": round(m[0], 4),
                        "mutation": round(m[1], 4), "acceptes": len(s["etat"].acceptes),
                        "appels": s["budget"].appels, "progres": progres}],
    }


def raison_arret(s: EtatGraphe) -> str:
    branches, mutation = mesure(s)
    if s["etat"].acceptes and branches >= config.OBJECTIF_BRANCHES and mutation >= config.OBJECTIF_MUTANTS:
        return "objectifs"
    if s.get("sans_progres", 0) >= config.MAX_TOURS_SANS_PROGRES:
        return "sans_progres"
    if s.get("tour", 0) >= config.MAX_TOURS:
        return "max_tours"
    if s["budget"].restants <= 0:
        return "budget"
    return ""


# --- Nœuds des agents (communs aux deux topologies) -------------------------------------
def _erreur(agent: str, s: EtatGraphe, exc: Exception) -> dict:
    if isinstance(exc, BudgetEpuise):
        return {"arret": "budget", "historique": [{"evenement": "budget_epuise", "agent": agent, "tour": s["tour"]}]}
    return {"historique": [{"evenement": "sortie_invalide", "agent": agent, "tour": s["tour"], "erreur": str(exc)[:300]}]}


def noeud_analyste(s: EtatGraphe) -> dict:
    if s.get("arret"):
        return {}
    try:
        liste = analyste.analyser(s["tache"], s["totaux"], s["etat"], s["avec_mutants"], s["budget"], s["repetition"])
    except (BudgetEpuise, ErreurSortieLLM) as exc:
        return _erreur("analyste", s, exc)
    return {"intentions": liste.intentions,
            "historique": [{"evenement": "analyste", "tour": s["tour"], "intentions": len(liste.intentions)}]}


def noeud_generateur(s: EtatGraphe) -> dict:
    if s.get("arret"):
        return {}
    try:
        tests = generateur.generer(s["tache"], s.get("intentions", []), s["totaux"], s["etat"], s["tour"],
                                   s["budget"], s["repetition"])
    except (BudgetEpuise, ErreurSortieLLM) as exc:
        return _erreur("generateur", s, exc)
    return {"candidats": s.get("candidats", []) + tests, "intentions": [],
            "tests_generes": s.get("tests_generes", 0) + len(tests),
            "historique": [{"evenement": "generateur", "tour": s["tour"], "tests": len(tests)}]}


def noeud_executeur(s: EtatGraphe) -> dict:
    if s.get("arret"):
        return {}
    a_executer = s.get("candidats", []) + s.get("a_reexecuter", [])
    if not a_executer:
        return {"candidats_executes": [], "historique": [{"evenement": "executeur", "tour": s["tour"], "tests": 0}]}
    rapport = executeur.executer(s["tache"].source, s["totaux"], s["etat"].acceptes, a_executer, s["etat"].apports)
    nouveaux_valides = [t.nom for t in a_executer if t.nom in rapport.valides]
    return {"rapport": rapport, "candidats_executes": a_executer, "candidats": [], "a_reexecuter": [],
            "historique": [{"evenement": "executeur", "tour": s["tour"], "tests": len(a_executer),
                            "valides": len(nouveaux_valides)}]}


def noeud_critique(s: EtatGraphe) -> dict:
    if s.get("arret") or not s.get("candidats_executes"):
        return {"rubriques": {}}
    rubriques, corriges, journal = critique.critiquer(s["tache"], s["candidats_executes"], s["rapport"], s["etat"],
                                                      s["budget"], s["repetition"])
    return {"rubriques": rubriques, "a_reexecuter": corriges,
            "historique": [{"evenement": "critique", "tour": s["tour"], "detail": journal}]}


def noeud_filtre(s: EtatGraphe) -> dict:
    """Règle 5, appliquée par le code même si le budget est épuisé (les jugements déjà faits comptent)."""
    if not s.get("candidats_executes"):
        return {}
    decisions, etat = decider(s["candidats_executes"], s["rapport"], s.get("rubriques", {}), s["etat"])
    return {"etat": etat, "candidats_executes": [], "rubriques": {},
            "historique": [{"evenement": "filtre", "tour": s["tour"],
                            "decisions": [d.model_dump() for d in decisions]}]}


# --- Topologie 1 : superviseur en étoile --------------------------------------------------
def noeud_superviseur(s: EtatGraphe) -> dict:
    if s.get("arret"):
        return {"suivant": END}
    plan, position = s.get("plan", []), s.get("position", 0)
    if position < len(plan):                      # on suit le plan du tour : aucun appel LLM
        return {"position": position + 1, "suivant": plan[position]}

    maj = fin_de_tour(s) if s["tour"] > 0 else {}
    arret = raison_arret({**s, **maj})
    if arret:
        return {**maj, "arret": arret, "suivant": END}
    tour = s["tour"] + 1
    try:                                          # le seul appel LLM du superviseur pour ce tour
        plan = superviseur.planifier(
            s["tache"], tour=tour, nb_acceptes=len(s["etat"].acceptes), branches=mesure(s)[0],
            mutation=mesure(s)[1], sans_progres={**s, **maj}.get("sans_progres", 0),
            nb_a_reexecuter=len(s.get("a_reexecuter", [])), nb_intentions=len(s.get("intentions", [])),
            avec_mutants=s["avec_mutants"], resume_precedent={**s, **maj}.get("resume_precedent", ""),
            budget=s["budget"], repetition=s["repetition"],
        ).etapes
        source_plan = "llm"
    except BudgetEpuise:
        return {**maj, "arret": "budget", "suivant": END}
    except ErreurSortieLLM:
        plan, source_plan = PLAN_PAR_DEFAUT, "defaut"
    evenement = {"evenement": "plan", "tour": tour, "etapes": plan, "source": source_plan}
    return {**maj, "historique": maj.get("historique", []) + [evenement], "tour": tour, "plan": plan,
            "position": 1, "suivant": plan[0]}


def construire_superviseur():
    g = StateGraph(EtatGraphe)
    g.add_node("superviseur", noeud_superviseur)
    g.add_node("analyste", noeud_analyste)
    g.add_node("generateur", noeud_generateur)
    g.add_node("executeur", noeud_executeur)
    g.add_node("critique", noeud_critique)
    g.add_node("filtre", noeud_filtre)
    g.add_edge(START, "superviseur")
    g.add_conditional_edges("superviseur", lambda s: s["suivant"],
                            ["analyste", "generateur", "executeur", "critique", END])
    for agent in ("analyste", "generateur", "executeur"):
        g.add_edge(agent, "superviseur")
    g.add_edge("critique", "filtre")              # le filtre (code) suit toujours le critique
    g.add_edge("filtre", "superviseur")
    return g.compile()


# --- Topologie 2 : chaîne linéaire ------------------------------------------------------------
def noeud_controle(s: EtatGraphe) -> dict:
    """Bilan du tour et arrêt (code) ; pas de LLM."""
    if s.get("arret"):
        return {"suivant": END}
    maj = fin_de_tour(s) if s["tour"] > 0 else {}
    arret = raison_arret({**s, **maj})
    if arret:
        return {**maj, "arret": arret, "suivant": END}
    return {**maj, "tour": s["tour"] + 1, "suivant": "analyste"}


def construire_chaine():
    g = StateGraph(EtatGraphe)
    for nom, f in [("controle", noeud_controle), ("analyste", noeud_analyste), ("generateur", noeud_generateur),
                   ("executeur", noeud_executeur), ("critique", noeud_critique), ("filtre", noeud_filtre)]:
        g.add_node(nom, f)
    g.add_edge(START, "controle")
    g.add_conditional_edges("controle", lambda s: s["suivant"], ["analyste", END])
    g.add_edge("analyste", "generateur")
    g.add_edge("generateur", "executeur")
    g.add_edge("executeur", "critique")
    g.add_edge("critique", "filtre")
    g.add_edge("filtre", "controle")
    return g.compile()


# --- Lancement d'une configuration -------------------------------------------------------------
def executer_graphe(nom: str, tache: Tache, repetition: int = 0) -> ResultatConfiguration:
    """nom : 'D' (superviseur, sans mutants), 'E' (superviseur, avec mutants), 'E-chaine' (chaîne, avec mutants)."""
    debut, budget = time.monotonic(), Budget()
    graphe = construire_chaine() if nom.endswith("chaine") else construire_superviseur()
    initial: EtatGraphe = {
        "tache": tache, "configuration": nom, "avec_mutants": nom.startswith("E"), "repetition": repetition,
        "budget": budget, "totaux": executeur.mesurer_totaux(tache.source), "tour": 0, "plan": [],
        "position": 0, "etat": EtatSuite(), "tests_generes": 0, "sans_progres": 0, "arret": "", "historique": [],
    }
    final = graphe.invoke(initial, {"recursion_limit": RECURSION_LIMIT})

    # Mesure finale identique à A/B/C : la suite acceptée, exécutée et mutée en entier.
    acceptes = final["etat"].acceptes
    res = ResultatConfiguration(configuration=nom, task_id=tache.task_id, repetition=repetition,
                                tests=acceptes, tests_generes=final.get("tests_generes", 0),
                                suite_verte=bool(acceptes), tours=final.get("tour", 0),
                                arret=final.get("arret", ""), historique=final.get("historique", []))
    return _completer(res, executer_suite(tache.source, acceptes), budget, debut)
