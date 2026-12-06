"""Lanceur de campagne : configurations x tâches x répétitions, avec reprise.

Usage (étape 5) : uv run python -m eval.run_campaign --configs A,B,C --partie dev
Campagne finale (étape 9) : --partie test30 --passes 3 (passe = toutes les configurations sur toutes les tâches).
Cible d'intégration (étape 8) : --partie cible (service library_api, 5 bugs injectés).
Relancer la MÊME commande après une interruption : les unités déjà faites sont
sautées (journal), les appels LLM déjà faits sortent du cache.

Chaque unité (configuration, tâche, répétition) :
1. exécute la configuration (côté agents : ne voit jamais la solution buggée) ;
2. ÉVALUATION : la suite livrée est exécutée sur la solution buggée
   (bug détecté = suite verte sur le code correct ET au moins un test échoue
   sur le code buggé) ;
3. est enregistrée dans results/campagnes/<nom>.jsonl ;
4. ses traces vont dans traces/<nom>/<config>_<tâche>_r<rép>.jsonl.
"""

import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pandas as pd
import typer
from rich.console import Console
from rich.table import Table

from eval.cible import bugs_detectes
from eval.incidents import incidents_campagne, incidents_trace, resume
from eval.journal import JournalCampagne
from eval.verite_terrain import source_buggee
from testgen import config, sandbox
from functools import partial

from testgen.configurations import CONFIGURATIONS as CONFIGURATIONS_ABC
from testgen.configurations import ResultatConfiguration
from testgen.graph import executer_graphe
from testgen.debit import QuotaJournalierEpuise, jour_quota
from testgen.execution import assembler, nom_fonction
from testgen.tasks import Tache, charger_taches
from testgen.tracing import trace_vers

console = Console()
# A, B, C (étape 5) ; D, E en superviseur et E en chaîne linéaire (étape 6).
RELANCES_PAR_PASSE = 1   # une unité en erreur est réessayée une fois dans sa passe, puis « non aboutie »
CONFIGURATIONS = {**CONFIGURATIONS_ABC, **{nom: partial(executer_graphe, nom) for nom in ("D", "E", "E-chaine")}}
COLONNES_MOYENNES = ["tests_generes", "nb_valides", "taux_valides", "suite_verte", "couverture_lignes",
                     "couverture_branches", "score_mutation", "bug_detecte", "tours", "appels_llm",
                     "jetons_entree", "jetons_sortie", "duree_s"]


def detecte_le_bug(tache: Tache, res: ResultatConfiguration) -> bool:
    """Évaluation seulement : la suite livrée échoue-t-elle sur la solution buggée ?"""
    if not res.suite_verte or not res.tests:
        return False  # une suite déjà rouge sur le code correct ne signale rien d'exploitable
    execution = sandbox.run_in_sandbox(source_buggee(tache.task_id), assembler(res.tests), coverage=False)
    if execution.erreur:
        return True  # le code buggé fait planter ou boucler la suite : le bug est visible
    noms = {t.nom for t in res.tests}
    vus = {nom_fonction(t.nom): t.statut for t in execution.runs[0].tests if nom_fonction(t.nom) in noms}
    return any(statut != "passed" for statut in vus.values()) or len(vus) < len(noms)


def executer_unite(nom_campagne: str, configuration: str, tache: Tache, repetition: int) -> dict:
    chemin = config.RACINE / "traces" / nom_campagne / f"{configuration}_{tache.task_id}_r{repetition}.jsonl"
    with trace_vers(chemin):
        res = CONFIGURATIONS[configuration](tache, repetition)
    ligne = res.model_dump()
    ligne["nb_valides"] = len(res.valides)
    ligne["taux_valides"] = round(len(res.valides) / res.tests_generes, 4) if res.tests_generes else 0.0
    if tache.mode == "integration":
        # Cible d'intégration : part des 5 bugs injectés que la suite (verte) fait échouer.
        detail = bugs_detectes(res.tests, tache.task_id) if res.suite_verte and res.tests else {}
        ligne["bugs_detectes"] = detail
        ligne["bug_detecte"] = round(sum(detail.values()) / len(detail), 4) if detail else 0.0
    else:
        ligne["bug_detecte"] = detecte_le_bug(tache, res)
    ligne["fichier_trace"] = str(chemin.relative_to(config.RACINE))
    ligne["incidents_api"] = incidents_trace(chemin)   # erreurs 429/5xx et temps perdu (rapport)
    return ligne


def unites(configs: list[str], taches: list[Tache], passes: int) -> list[str]:
    """Clés « config|tâche|passe » dans l'ordre d'exécution : la passe p (toutes les configurations
    sur toutes les tâches) est finie avant la passe p + 1. La clé garde l'indice de répétition (0, 1, 2)."""
    return [f"{c}|{t.task_id}|{p}" for p in range(passes) for t in taches for c in configs]


def lancer(nom: str, configs: list[str], taches: list[Tache], passes: int, workers: int,
           reessayer_non_abouties: bool = False) -> tuple[JournalCampagne, bool]:
    """Exécute les passes dans l'ordre. Renvoie (journal, quota du jour atteint)."""
    journal = JournalCampagne(config.DOSSIER_RESULTATS / "campagnes" / f"{nom}.jsonl")
    if reessayer_non_abouties:
        console.print(f"{journal.oublier_non_abouties()} unité(s) non aboutie(s) à refaire")
    arret = threading.Event()
    quota: list[Exception] = []

    def traiter_tache(tache: Tache, passe: int, echecs: dict[str, str]) -> None:
        # Les configurations d'une même tâche passent dans l'ordre, dans le même fil :
        # A, B et le 1er tour de C partagent ainsi la génération (cache).
        for c in configs:
            cle = f"{c}|{tache.task_id}|{passe}"
            if arret.is_set() or journal.deja_fait(cle):
                continue
            try:
                journal.enregistrer(cle, executer_unite(nom, c, tache, passe))
                echecs.pop(cle, None)
                console.log(f"{cle} terminé")
            except QuotaJournalierEpuise as exc:
                quota.append(exc)
                arret.set()
            except Exception as exc:  # une unité en erreur n'arrête pas la campagne
                echecs[cle] = f"{type(exc).__name__} : {exc}"
                console.log(f"[red]{cle} : {echecs[cle][:200]}[/red]")

    toutes = unites(configs, taches, passes)
    a_faire = sum(not journal.deja_fait(cle) for cle in toutes)
    console.print(f"Campagne {nom} (profil {journal.profil}) : {a_faire} unités à faire sur {len(toutes)} "
                  f"({passes} passe(s) x {len(taches)} tâches x {len(configs)} configurations)")
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for passe in range(passes):
            echecs: dict[str, str] = {}
            # Un balayage, puis un second pour les unités en erreur (503/504 passagers).
            for balayage in range(1 + RELANCES_PAR_PASSE):
                if balayage and echecs:
                    console.print(f"Passe {passe + 1} : nouvel essai de {len(echecs)} unité(s) en erreur")
                list(pool.map(partial(traiter_tache, passe=passe, echecs=echecs), taches))
                if arret.is_set() or not echecs:
                    break
            if arret.is_set():
                break
            # Toujours en erreur : « non aboutie », pour que la passe soit complète (exclusion affichée).
            for cle, raison in echecs.items():
                journal.marquer_non_aboutie(cle, raison)
                console.print(f"[yellow]{cle} non aboutie : {raison[:120]}[/yellow]")
            console.print(f"[bold]Passe {passe + 1}/{passes} complète[/bold]")

    if quota:
        console.print(f"[yellow]Arrêt propre : {quota[0]}[/yellow]")
    return journal, bool(quota)


def attendre_nouveau_jour_quota() -> None:
    """Dort jusqu'au changement de jour des quotas Google (minuit, heure du Pacifique) + 5 min."""
    jour = jour_quota()
    console.print(f"[yellow]Quota du jour {jour} atteint : attente du jour suivant (heure du Pacifique)[/yellow]")
    while jour_quota() == jour:
        time.sleep(300)
    time.sleep(300)


def references(partie: str) -> dict | None:
    """Ligne de référence : tests d'origine (étapes 2 et 3)."""
    try:
        verif = pd.read_csv(config.DOSSIER_RESULTATS / f"verification_{partie}.csv")
        mut = pd.read_csv(config.DOSSIER_RESULTATS / f"mutation_origine_{partie}.csv")
    except FileNotFoundError:
        return None
    return {"configuration": "tests d'origine", "couverture_lignes": verif.couverture_lignes.mean(),
            "couverture_branches": verif.couverture_branches.mean(), "score_mutation": mut.score.mean(),
            "bug_detecte": (verif.passe_sur_correct & verif.echoue_sur_buggee).mean(), "suite_verte": 1.0}


def tableau(journal: JournalCampagne, configs: list[str], partie: str, nom: str) -> pd.DataFrame:
    df = pd.DataFrame(journal.resultats())
    if df.empty:
        return df
    df = df[df.configuration.isin(configs)]
    colonnes = [c for c in df.columns if c not in ("tests", "historique", "valides", "appels_par_agent")]
    df[colonnes].to_csv(config.DOSSIER_RESULTATS / f"{nom}.csv", index=False)

    synthese = df.groupby("configuration")[COLONNES_MOYENNES].mean().reindex(configs)
    synthese.insert(0, "unites", df.groupby("configuration").size().reindex(configs))
    ref = references(partie)
    table = Table(title=f"Campagne {nom} — moyennes par unité (tâche x répétition)")
    entetes = ["config", "unités", "tests gén.", "valides %", "suite verte", "lignes", "branches",
               "mutation", "bug détecté", "tours", "appels", "jetons in", "jetons out", "durée"]
    for e in entetes:
        table.add_column(e, justify="right")
    pct = lambda x: f"{x:.1%}" if pd.notna(x) else "-"  # noqa: E731
    for c, l in synthese.iterrows():
        table.add_row(c, str(int(l.unites)), f"{l.tests_generes:.1f}", pct(l.taux_valides), pct(l.suite_verte),
                      pct(l.couverture_lignes), pct(l.couverture_branches), pct(l.score_mutation),
                      pct(l.bug_detecte), f"{l.tours:.1f}", f"{l.appels_llm:.1f}", f"{l.jetons_entree:.0f}",
                      f"{l.jetons_sortie:.0f}", f"{l.duree_s:.0f} s")
    if ref:
        table.add_row("origine", "", "", "", pct(ref["suite_verte"]), pct(ref["couverture_lignes"]),
                      pct(ref["couverture_branches"]), pct(ref["score_mutation"]), pct(ref["bug_detecte"]),
                      "", "", "", "", "")
    console.print(table)
    if "arret" in df:
        console.print("Raisons d'arrêt :", df.groupby(["configuration", "arret"]).size().to_dict())
    # Recalculé depuis les traces : vaut aussi pour les unités enregistrées sans le champ incidents_api.
    console.print("Incidents de l'API :", resume(incidents_campagne(nom)))
    return synthese


def main(configs: str = "A,B,C", partie: str = "dev", passes: int = 1, workers: int = 4,
         nom: str | None = None, taches: str | None = None, attendre_quota: bool = False,
         reessayer_non_abouties: bool = False) -> None:
    """--passes 3 : trois passes complètes l'une après l'autre (répétitions 0, 1, 2).
    --taches HumanEval_0,HumanEval_2 : seulement ces tâches de la partie (essai rapide).
    --attendre-quota : quota du jour atteint -> attendre minuit (Pacifique) et continuer (processus de nuit).
    --reessayer-non-abouties : refaire les unités marquées non abouties."""
    liste = [c.strip() for c in configs.split(",")]
    inconnues = set(liste) - set(CONFIGURATIONS)
    if inconnues:
        raise typer.BadParameter(f"configurations inconnues : {inconnues}")
    nom = nom or f"{partie}_{''.join(liste)}_{config.profil_actif()}"
    choisies = charger_taches(partie)
    if taches:
        voulues = [t.strip() for t in taches.split(",")]
        choisies = [t for t in choisies if t.task_id in voulues]
        if len(choisies) != len(voulues):
            raise typer.BadParameter(f"tâches absentes de la partie {partie} : {set(voulues) - {t.task_id for t in choisies}}")
    while True:
        journal, quota_atteint = lancer(nom, liste, choisies, passes, workers, reessayer_non_abouties)
        if not (quota_atteint and attendre_quota):
            break
        attendre_nouveau_jour_quota()
    tableau(journal, liste, partie, nom)


if __name__ == "__main__":
    typer.run(main)
