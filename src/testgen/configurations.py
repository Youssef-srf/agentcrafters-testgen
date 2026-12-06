"""Configurations de référence A, B, C (étape 5).

A : un seul appel au générateur ; la suite est livrée telle quelle.
B : même génération que A, puis exécution : on ne garde que les tests qui
    passent 3 fois sur 3 sur le code correct.
C : B, puis réflexion avec retour EXTERNE : à chaque tour le générateur reçoit
    les tests en échec (avec l'erreur) et les lignes / branches non couvertes.
    Arrêt (règle 6) : objectifs atteints, 2 tours sans progrès, 5 tours ou
    budget de 12 appels épuisé.

A, B et le 1er tour de C envoient exactement le même prompt (même répétition) :
la réponse est partagée par le cache, la comparaison est donc appariée.
Aucune de ces configurations ne voit les mutants (c'est le rôle de E).
"""

import time

from pydantic import BaseModel

from testgen import config, mcp_client, prompts
from testgen.execution import RapportSuite
from testgen.llm import Budget, BudgetEpuise, ErreurSortieLLM, appeler_structure
from testgen.sandbox import Couverture
from testgen.schemas import GeneratedTest, SuiteGeneree
from testgen.tasks import Tache

MIN_TESTS, MAX_TESTS = 5, 10
MAX_TESTS_REFLEXION = 6
TEMPERATURE = 0.2


class ResultatConfiguration(BaseModel):
    configuration: str
    task_id: str
    repetition: int
    tests: list[GeneratedTest] = []   # suite LIVRÉE (A : tout ; B, C : tests valides)
    valides: list[str] = []
    tests_generes: int = 0
    suite_verte: bool = False         # la suite livrée passe entièrement (3/3) sur le code correct
    couverture_lignes: float = 0.0
    couverture_branches: float = 0.0
    score_mutation: float = 0.0
    mutants: int = 0
    mutants_tues: int = 0
    tours: int = 0
    arret: str = ""
    appels_llm: int = 0
    appels_par_agent: dict[str, int] = {}
    jetons_entree: int = 0
    jetons_sortie: int = 0
    duree_s: float = 0.0
    erreur: str = ""
    historique: list[dict] = []


# --- Mise en forme des prompts --------------------------------------------------
def numeroter(source: str) -> str:
    return "\n".join(f"{i:3d} | {ligne}" for i, ligne in enumerate(source.splitlines(), start=1))


def decrire_couverture(source: str, couverture: Couverture | None) -> str:
    if couverture is None:
        return "Aucun test validé pour l'instant : rien n'est couvert."
    lignes = source.splitlines()
    texte = lambda n: lignes[n - 1].strip() if 0 < n <= len(lignes) else ""  # noqa: E731
    morceaux = [
        f"Lignes : {couverture.lignes_couvertes}/{couverture.lignes_totales} ; "
        f"branches : {couverture.branches_couvertes}/{couverture.branches_totales}."
    ]
    if couverture.lignes_manquantes:
        morceaux.append("Lignes jamais exécutées :")
        morceaux += [f"  ligne {n} : `{texte(n)}`" for n in couverture.lignes_manquantes]
    if couverture.branches_manquantes:
        morceaux.append("Branches jamais prises :")
        for depart, arrivee in couverture.branches_manquantes:
            cible = f"ligne {arrivee} (`{texte(arrivee)}`)" if arrivee > 0 else "sortie de la fonction"
            morceaux.append(f"  ligne {depart} (`{texte(depart)}`) -> {cible}")
    if len(morceaux) == 1:
        morceaux.append("Tout est couvert.")
    return "\n".join(morceaux)


def decrire_valides(tests: list[GeneratedTest]) -> str:
    return "\n".join(f"- {t.nom} : {t.intention}" for t in tests) or "(aucun)"


def decrire_echecs(echecs: list[tuple[GeneratedTest, str]]) -> str:
    if not echecs:
        return "(aucun)"
    return "\n\n".join(
        f"### {t.nom}\n```python\n{t.code.strip()}\n```\nErreur : {message.strip()[:600] or 'échec sans message'}"
        for t, message in echecs
    )


# --- Appels au générateur ----------------------------------------------------------
def prompt_initial(tache: Tache) -> str:
    """Prompt du 1er appel au générateur (aussi rendu par le prompt MCP generer_tests)."""
    return prompts.charger(
        "generateur_initial", mode=tache.mode, entry_point=tache.entry_point, spec=tache.spec.strip(),
        source_numerote=numeroter(tache.source), min_tests=MIN_TESTS, max_tests=MAX_TESTS,
    )


def generer_initial(tache: Tache, budget: Budget, repetition: int) -> SuiteGeneree:
    prompt = prompt_initial(tache)
    return appeler_structure("generateur", prompt, SuiteGeneree,
                             systeme=prompts.charger("generateur_systeme", mode=tache.mode),
                             temperature=TEMPERATURE, budget=budget, repetition=repetition)


def generer_reflexion(tache: Tache, valides: list[GeneratedTest], echecs: list[tuple[GeneratedTest, str]],
                      rapport: RapportSuite | None, budget: Budget, repetition: int) -> SuiteGeneree:
    prompt = prompts.charger(
        "generateur_reflexion", mode=tache.mode, entry_point=tache.entry_point, spec=tache.spec.strip(),
        source_numerote=numeroter(tache.source), tests_valides=decrire_valides(valides),
        tests_en_echec=decrire_echecs(echecs),
        couverture=decrire_couverture(tache.source, rapport.couverture if rapport and rapport.valides else None),
        max_tests=MAX_TESTS_REFLEXION,
    )
    return appeler_structure("generateur", prompt, SuiteGeneree,
                             systeme=prompts.charger("generateur_systeme", mode=tache.mode),
                             temperature=TEMPERATURE, budget=budget, repetition=repetition)


def renommer_collisions(nouveaux: list[GeneratedTest], existants: set[str], tour: int) -> list[GeneratedTest]:
    """Un nouveau test qui reprend le nom d'un test déjà validé est renommé (suffixe _t<tour>)."""
    res = []
    for t in nouveaux:
        if t.nom in existants:
            nom = f"{t.nom}_t{tour}"
            t = GeneratedTest(nom=nom, intention=t.intention, code=t.code.replace(f"def {t.nom}(", f"def {nom}(", 1))
        res.append(t)
    return res


# --- Configurations ----------------------------------------------------------------
def _completer(res: ResultatConfiguration, rapport: RapportSuite, budget: Budget, debut: float) -> ResultatConfiguration:
    res.valides = rapport.valides
    res.couverture_lignes = round(rapport.taux_lignes, 4)
    res.couverture_branches = round(rapport.taux_branches, 4)
    res.score_mutation = round(rapport.score_mutation, 4)
    if rapport.mutation and rapport.valides:
        res.mutants, res.mutants_tues = len(rapport.mutation.mutants), len(rapport.mutation.tues)
    res.appels_llm, res.appels_par_agent = budget.appels, dict(budget.par_agent)
    res.jetons_entree, res.jetons_sortie = budget.jetons_entree, budget.jetons_sortie
    res.duree_s = round(time.monotonic() - debut, 1)
    return res


def configuration_A_ou_B(nom: str, tache: Tache, repetition: int = 0) -> ResultatConfiguration:
    debut, budget = time.monotonic(), Budget()
    res = ResultatConfiguration(configuration=nom, task_id=tache.task_id, repetition=repetition, tours=1)
    try:
        suite = generer_initial(tache, budget, repetition)
    except ErreurSortieLLM as exc:
        res.erreur, res.arret = str(exc)[:500], "sortie_invalide"
        return _completer(res, RapportSuite(), budget, debut)
    rapport = mcp_client.executer_suite(tache, suite.tests)  # tools/call (règle 3)
    res.tests_generes = len(suite.tests)
    if nom == "A":
        res.tests = suite.tests                                   # livrée telle quelle
        res.suite_verte = len(rapport.valides) == len(suite.tests)
    else:
        res.tests = [t for t in suite.tests if t.nom in rapport.valides]  # filtrée par l'exécution
        res.suite_verte = bool(res.tests)
    res.arret = "un_seul_appel"
    return _completer(res, rapport, budget, debut)


def configuration_A(tache: Tache, repetition: int = 0) -> ResultatConfiguration:
    return configuration_A_ou_B("A", tache, repetition)


def configuration_B(tache: Tache, repetition: int = 0) -> ResultatConfiguration:
    return configuration_A_ou_B("B", tache, repetition)


def configuration_C(tache: Tache, repetition: int = 0) -> ResultatConfiguration:
    debut, budget = time.monotonic(), Budget()
    res = ResultatConfiguration(configuration="C", task_id=tache.task_id, repetition=repetition)
    valides: list[GeneratedTest] = []
    echecs: list[tuple[GeneratedTest, str]] = []
    rapport: RapportSuite = RapportSuite()
    meilleur = (-1.0, -1.0)   # (branches, mutation)
    sans_progres = 0
    res.arret = "max_tours"

    for tour in range(1, config.MAX_TOURS + 1):
        if budget.restants <= 0:
            res.arret = "budget"
            break
        try:
            if tour == 1:
                suite = generer_initial(tache, budget, repetition)
            else:
                suite = generer_reflexion(tache, valides, echecs, rapport, budget, repetition)
        except BudgetEpuise:
            res.arret = "budget"
            break
        except ErreurSortieLLM as exc:
            res.erreur = str(exc)[:500]
            res.historique.append({"tour": tour, "erreur": "sortie_invalide"})
            sans_progres += 1
            if sans_progres >= config.MAX_TOURS_SANS_PROGRES:
                res.arret = "sans_progres"
                break
            continue

        nouveaux = renommer_collisions(suite.tests, {t.nom for t in valides}, tour)
        res.tests_generes += len(nouveaux)
        candidats = valides + nouveaux
        rapport = mcp_client.executer_suite(tache, candidats)  # tools/call (règle 3)
        valides = [t for t in candidats if t.nom in rapport.valides]
        echecs = [(t, rapport.messages.get(t.nom, "")) for t in nouveaux if t.nom not in rapport.valides]
        res.tours = tour
        mesure = (rapport.taux_branches, rapport.score_mutation)
        res.historique.append({"tour": tour, "nouveaux": len(nouveaux), "valides": len(valides),
                               "echecs": len(echecs), "branches": round(mesure[0], 4),
                               "mutation": round(mesure[1], 4), "appels": budget.appels})

        if mesure[0] >= config.OBJECTIF_BRANCHES and mesure[1] >= config.OBJECTIF_MUTANTS:
            res.arret = "objectifs"
            break
        if mesure[0] > meilleur[0] or mesure[1] > meilleur[1]:
            meilleur = (max(meilleur[0], mesure[0]), max(meilleur[1], mesure[1]))
            sans_progres = 0
        else:
            sans_progres += 1
            if sans_progres >= config.MAX_TOURS_SANS_PROGRES:
                res.arret = "sans_progres"
                break

    res.tests = valides
    res.suite_verte = bool(valides)
    return _completer(res, rapport, budget, debut)


CONFIGURATIONS = {"A": configuration_A, "B": configuration_B, "C": configuration_C}
