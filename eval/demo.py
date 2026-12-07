"""Démo de soutenance (étape 10) : rejoue deux unités déjà calculées, UNIQUEMENT depuis le cache des réponses.

    uv run python -m eval.demo            (ou scripts\\demo.ps1)
    uv run python -m eval.demo --partie e     # seulement la partie 1 ; --partie c : seulement la partie 2

1. E (superviseur) sur HumanEval_29, passe 2 : plan, intentions, 3 tests notés 6/6 par le critique,
   et le filtre (règle 5, du code) qui n'en accepte qu'un.
2. C (réflexion) sur la cible FastAPI library_api, passe 1 : deux tests faux (« déjá »), le retour de
   pytest, leur réparation au tour suivant, puis les 5 bugs injectés détectés.

Les unités sont réellement réexécutées : agents, serveur MCP testlab, tests dans le conteneur Docker.
Seules les réponses du LLM viennent du cache (`.cache/llm_cache.sqlite`) : TESTGEN_CACHE_SEUL=1 est
imposé, donc une réponse absente du cache arrête la démo avec un message clair, SANS appeler l'API
(aucune clé nécessaire). Les données HumanEvalPack sont lues dans le cache local de Hugging Face
(mode hors ligne). Traces de la démo : traces/demo/. Rien n'est écrit dans les journaux de campagne.
"""

import json
import os
import re
import time

# Avant tout import qui lirait ces variables : jamais d'API, jamais Ollama, données hors ligne.
os.environ["TESTGEN_CACHE_SEUL"] = "1"
os.environ["TESTGEN_PROFIL"] = "gemma"           # le profil des campagnes finales (empreinte du cache)
os.environ.pop("TESTGEN_FOURNISSEUR", None)
os.environ.setdefault("HF_DATASETS_OFFLINE", "1")
os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("HF_HUB_VERBOSITY", "error")       # pas d'avertissements Hugging Face à l'écran
os.environ.setdefault("DATASETS_VERBOSITY", "error")
# Avertissement « HF_TOKEN absent » (UserWarning, aussi dans le sous-processus du serveur MCP) : sans objet
# hors ligne, masqué pour la lisibilité devant le jury.
os.environ.setdefault("PYTHONWARNINGS", "ignore::UserWarning")
import warnings  # noqa: E402

warnings.filterwarnings("ignore", category=UserWarning)

import typer  # noqa: E402
from rich.console import Console  # noqa: E402
from rich.markup import escape  # noqa: E402
from rich.panel import Panel  # noqa: E402
from rich.rule import Rule  # noqa: E402
from rich.syntax import Syntax  # noqa: E402
from rich.table import Table  # noqa: E402

from eval.run_campaign import executer_unite  # noqa: E402
from testgen import config  # noqa: E402
from testgen.llm import ReponseAbsenteDuCache  # noqa: E402
from testgen.tasks import charger_tache  # noqa: E402
from testgen.tracing import lire_traces  # noqa: E402

console = Console()
NOM = "demo"
UNITES = {
    "e": ("E", "HumanEval_29", 1, "E (superviseur, agents, critique, filtre) sur HumanEval_29, passe 2"),
    "c": ("C", "library_api", 0, "C (réflexion sur le retour de pytest) sur la cible FastAPI, passe 1"),
}


# --- Lecture de la trace -------------------------------------------------------------------------------
def _json(texte):
    if isinstance(texte, (dict, list)) or texte is None:
        return texte
    try:
        return json.loads(texte)
    except json.JSONDecodeError:
        from testgen.llm import extraire_json
        return json.loads(extraire_json(texte))


def _prompt(trace: dict) -> str:
    conv = (trace.get("entree") or {}).get("conversation") or [{}]
    return conv[0].get("texte", "")


def _test_juge(trace: dict) -> str:
    m = re.search(r"## Test (?:à juger|en échec)\s*```python\s*def (\w+)", _prompt(trace))
    return m.group(1) if m else "?"


def _pct(x) -> str:
    return f"{x:.1%}".replace(".", ",")


class Etapes:
    """Numérotation des étapes affichées."""
    def __init__(self):
        self.n = 0

    def titre(self, texte: str) -> None:
        self.n += 1
        console.print(f"\n[bold cyan]{self.n}. {texte}[/bold cyan]")


# --- Affichage des événements --------------------------------------------------------------------------
def afficher_tests(sortie: dict, deja_vus: dict[str, str]) -> None:
    for t in sortie.get("tests", []):
        avant = deja_vus.get(t["nom"])
        if avant is not None and avant != t["code"]:
            console.print(f"   [yellow]réécrit[/yellow] {t['nom']} — lignes modifiées :")
            anciennes, nouvelles = set(avant.splitlines()), set(t["code"].splitlines())
            for l in avant.splitlines():
                if l not in nouvelles:
                    console.print(f"     [red]- {escape(l.strip())}[/red]")
            for l in t["code"].splitlines():
                if l not in anciennes:
                    console.print(f"     [green]+ {escape(l.strip())}[/green]")
        elif avant is None:
            console.print(f"   • {t['nom']}")
        deja_vus[t["nom"]] = t["code"]


def afficher_pytest(sortie: dict) -> None:
    rapport = sortie["rapport"]
    table = Table(show_header=True, header_style="bold", box=None, pad_edge=False)
    table.add_column("test")
    table.add_column("3 exécutions sur le code correct")
    table.add_column("message (premier échec)")
    for nom, statuts in rapport["statuts"].items():
        ok = statuts == ["passed"] * config.NB_EXECUTIONS_VALIDATION
        msg = (rapport.get("messages") or {}).get(nom, "")
        ligne = next((l.strip() for l in msg.splitlines() if "Error" in l or "assert" in l), msg[:90])
        table.add_row(nom, f"[green]{' '.join(statuts)}[/green]" if ok else f"[red]{' '.join(statuts)}[/red]",
                      escape(ligne[:110]))
    console.print(table)
    c = rapport.get("couverture")
    if c:
        console.print(f"   couverture des tests valides : lignes {c['lignes_couvertes']}/{c['lignes_totales']}, "
                      f"branches {c['branches_couvertes']}/{c['branches_totales']}")


def afficher_mutants(sortie: dict, initial: bool = False) -> None:
    tueurs = sortie.get("tueurs", {})
    if initial:
        console.print(f"   {len(tueurs)} mutants (6 opérateurs ast) :")
        for m in sortie.get("mutants", [])[:4]:
            console.print(f"     {m['id']} {escape(m['description'])}")
        return
    tues = sum(1 for v in tueurs.values() if v)
    console.print(f"   mutants tués : {tues}/{len(tueurs)} (score {_pct(sortie.get('score', 0))})")
    if len(tueurs) <= 4:
        for m in sortie.get("mutants", []):
            console.print(f"     {m['id']} tué par : {', '.join(tueurs.get(m['id']) or []) or 'aucun test'}")


def afficher_filtre(evenement: dict) -> None:
    table = Table(box=None, header_style="bold")
    for c in ("test", "grille", "+ branches", "+ mutants", "décision"):
        table.add_column(c)
    for d in evenement["decisions"]:
        decision = "[green]ACCEPTÉ[/green]" if d["accepte"] else f"[red]refusé[/red] : {d['motif']}"
        table.add_row(d["nom"], f"{d['score']}/6" if d.get("score") is not None else "–",
                      str(d.get("branches_gagnees", 0)), str(d.get("mutants_gagnes", 0)), decision)
    console.print(table)


def raconter(fichier, ligne: dict, etapes: Etapes) -> None:
    """Parcourt la trace de l'unité dans l'ordre et l'affiche étape par étape."""
    filtres = [e for e in ligne["historique"] if e.get("evenement") == "filtre"]
    deja_vus: dict[str, str] = {}
    critique_en_cours = False
    tour_c = 0
    initial = True
    traces = [t for t in lire_traces(fichier) if t["type"] in ("llm", "outil")]
    dernier_llm = max((i for i, t in enumerate(traces) if t["type"] == "llm"), default=-1)
    graphe = ligne["configuration"] in ("D", "E", "E-chaine")
    for i, t in enumerate(traces):
        agent = t["agent"]
        if graphe and t["type"] == "outil" and i > dernier_llm and not filtres:
            break   # mesure finale de la suite acceptée : résumée plus bas
        if critique_en_cours and agent != "critique" and filtres:
            etapes.titre("Filtre (règle 5, du CODE) : 3/3, grille >= 5/6, gain de branche ou de mutant")
            afficher_filtre(filtres.pop(0))
            critique_en_cours = False
        if t["type"] == "llm":
            source = "cache" if t.get("cache") else "API"
            if not t.get("valide"):
                console.print(f"   [yellow]{agent} : sortie refusée par pydantic -> relance courte "
                              "(prompt initial + réponse fautive + erreur exacte)[/yellow]")
                continue
            sortie = _json(t["sortie_brute"])
            if agent == "superviseur":
                etapes.titre(f"Superviseur : plan du tour (réponse {source})")
                console.print(f"   étapes : {' -> '.join(sortie['etapes'])}")
                console.print(f"   [dim]{escape(sortie['justification'])}[/dim]")
            elif agent == "analyste":
                etapes.titre(f"Analyste-Couverture : intentions de test (réponse {source})")
                for i in sortie["intentions"]:
                    console.print(f"   • {escape('[' + i['cible'] + ']')} {escape(i['comportement'])}")
                    console.print(f"     entrée {escape(i['entree'])} -> attendu {escape(i['attendu'][:90])}")
            elif agent == "generateur":
                if ligne["configuration"] == "C":
                    tour_c += 1
                    quoi = "suite initiale" if tour_c == 1 else "réflexion : correction des échecs et nouveaux tests"
                    etapes.titre(f"Générateur, tour {tour_c} — {quoi} (réponse {source})")
                else:
                    etapes.titre(f"Générateur-Tests : un test par intention (réponse {source})")
                afficher_tests(sortie, deja_vus)
                if ligne["configuration"] != "C" and sortie.get("tests"):
                    console.print(Syntax(sortie["tests"][0]["code"], "python", theme="ansi_dark", padding=(0, 3)))
            elif agent == "critique":
                if not critique_en_cours:
                    etapes.titre("Critique-Pertinence : grille de 6 critères, un appel par test")
                    critique_en_cours = True
                if "diagnostic" in sortie:
                    console.print(f"   réparation de {_test_juge(t)} : {sortie['decision']} — {escape(sortie['diagnostic'][:100])}")
                else:
                    score = sum(bool(sortie[k]) for k in ("affirme_un_comportement", "oracle_issu_de_la_spec",
                                "deterministe", "un_seul_comportement", "nom_descriptif", "pas_de_doublon"))
                    console.print(f"   {_test_juge(t)} : {score}/6 (somme faite par le code) — "
                                  f"[dim]{escape(sortie.get('commentaire', '')[:90])}[/dim]")
        else:
            outil = (t.get("entree") or {}).get("outil")
            sortie = _json(t["sortie_brute"])
            if not isinstance(sortie, dict):
                continue
            if outil == "get_coverage_gaps":
                etapes.titre("État initial (serveur MCP testlab, tools/call get_coverage_gaps et run_mutants)")
                console.print(f"   lignes à couvrir {sortie['lignes']}, branches {sortie['branches'] or 'aucune'}")
            elif outil == "run_tests":
                initial = False   # les mutants qui suivent sont ceux de ces tests, pas l'état initial
                etapes.titre("Exécuteur : pytest dans le conteneur Docker (tools/call run_tests)")
                afficher_pytest(sortie)
            elif outil == "run_mutants":
                afficher_mutants(sortie, initial=initial)
                initial = False
    if filtres:
        etapes.titre("Filtre (règle 5, du CODE) : 3/3, grille >= 5/6, gain de branche ou de mutant")
        afficher_filtre(filtres.pop(0))


def scores_finaux(ligne: dict, etapes: Etapes) -> None:
    etapes.titre("Mesure finale : la suite livrée, réexécutée et mutée en entier")
    t = Table(box=None, header_style="bold")
    for c in ("tests livrés", "suite verte", "lignes", "branches", "mutation", "appels LLM", "arrêt"):
        t.add_column(c)
    t.add_row(str(len(ligne["tests"])), "oui" if ligne["suite_verte"] else "non", _pct(ligne["couverture_lignes"]),
              _pct(ligne["couverture_branches"]), _pct(ligne["score_mutation"]), str(ligne["appels_llm"]),
              ligne["arret"])
    console.print(t)
    if ligne.get("bugs_detectes"):
        etapes.titre("Évaluation : la suite verte contre les 5 bugs injectés (Docker)")
        for bug, ok in ligne["bugs_detectes"].items():
            console.print(f"   {bug} : {'[green]détecté[/green]' if ok else '[red]non détecté[/red]'}")
    else:
        etapes.titre("Évaluation : la suite contre la solution buggée de HumanEvalPack (Docker)")
        console.print("   bug réel : " + ("[green]détecté[/green]" if ligne["bug_detecte"] else "[red]non détecté[/red]"))


def jouer(cle: str) -> float:
    configuration, task_id, repetition, titre = UNITES[cle]
    console.print(Rule(f"[bold]{titre}[/bold]"))
    tache = charger_tache(task_id)
    fichier = config.RACINE / "traces" / NOM / f"{configuration}_{task_id}_r{repetition}.jsonl"
    fichier.unlink(missing_ok=True)   # une trace neuve par démo
    debut = time.monotonic()
    with console.status(f"Exécution réelle de {configuration} sur {task_id} (agents, MCP, Docker ; LLM depuis le cache)…"):
        try:
            ligne = executer_unite(NOM, configuration, tache, repetition)
        except ReponseAbsenteDuCache as exc:
            console.print(Panel(f"{exc}\n\nLa démo s'arrête : aucune requête n'a été envoyée à l'API. "
                                "Vérifier que .cache/llm_cache.sqlite est celui des campagnes finales et que le "
                                "code des prompts n'a pas changé depuis.", title="Réponse absente du cache",
                                border_style="red"))
            raise typer.Exit(2) from exc
    duree = time.monotonic() - debut
    etapes = Etapes()
    raconter(fichier, ligne, etapes)
    scores_finaux(ligne, etapes)
    console.print(f"\n[dim]Durée de la partie : {duree:.0f} s (exécution réelle ; affichage instantané). "
                  f"Trace : {fichier.relative_to(config.RACINE)}[/dim]")
    return duree


def main(partie: str = typer.Option("tout", help="e, c ou tout")) -> None:
    cles = ["e", "c"] if partie == "tout" else [partie]
    durees = {c: jouer(c) for c in cles}
    console.print(Rule())
    console.print("Durées : " + ", ".join(f"partie {i} ({UNITES[c][0]} {UNITES[c][1]}) {d:.0f} s"
                                          for i, (c, d) in enumerate(durees.items(), 1)))


if __name__ == "__main__":
    typer.run(main)
