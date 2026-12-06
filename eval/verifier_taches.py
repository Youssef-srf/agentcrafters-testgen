"""Démo de l'étape 2 : les tests d'origine passent sur le code correct et échouent
sur le code buggé, pour toutes les tâches d'une partie.

Usage : uv run python -m eval.verifier_taches --partie dev
Écrit results/verification_<partie>.csv ; code de sortie 1 si une tâche est anormale.
"""

from concurrent.futures import ThreadPoolExecutor

import pandas as pd
import typer
from rich.console import Console
from rich.table import Table

from eval.verite_terrain import source_buggee, tests_origine
from testgen import config, sandbox
from testgen.tasks import charger_taches

console = Console()


def tous_passent(res: sandbox.ResultatSandbox) -> bool:
    return not res.erreur and bool(res.runs) and bool(res.runs[0].tests) and all(
        t.statut == "passed" for r in res.runs for t in r.tests
    )


def verifier(tache) -> dict:
    tests = tests_origine(tache.task_id)
    correct = sandbox.run_in_sandbox(tache.source, tests)
    buggee = sandbox.run_in_sandbox(source_buggee(tache.task_id), tests, coverage=False)
    c = correct.couverture
    return {
        "task_id": tache.task_id,
        "passe_sur_correct": tous_passent(correct),
        "echoue_sur_buggee": not tous_passent(buggee),
        "couverture_lignes": round(c.taux_lignes, 3) if c else None,
        "couverture_branches": round(c.taux_branches, 3) if c else None,
        "erreur": correct.erreur or (correct.runs[0].sortie[-300:] if not tous_passent(correct) else ""),
    }


def main(partie: str = "dev", workers: int = 4) -> None:
    taches = charger_taches(partie)
    with console.status(f"Vérification de {len(taches)} tâches ({partie})…"):
        with ThreadPoolExecutor(max_workers=workers) as pool:
            lignes = list(pool.map(verifier, taches))

    df = pd.DataFrame(lignes)
    config.DOSSIER_RESULTATS.mkdir(exist_ok=True)
    chemin = config.DOSSIER_RESULTATS / f"verification_{partie}.csv"
    df.to_csv(chemin, index=False)

    table = Table(title=f"Tests d'origine — partie {partie}")
    for col in ("task_id", "correct", "buggée", "lignes", "branches"):
        table.add_column(col)
    for l in lignes:
        table.add_row(
            l["task_id"],
            "[green]passe[/green]" if l["passe_sur_correct"] else "[red]ÉCHOUE[/red]",
            "[green]échoue[/green]" if l["echoue_sur_buggee"] else "[red]PASSE[/red]",
            f"{l['couverture_lignes']:.0%}", f"{l['couverture_branches']:.0%}",
        )
    console.print(table)

    ok = df.passe_sur_correct & df.echoue_sur_buggee
    console.print(
        f"{ok.sum()}/{len(df)} tâches conformes | couverture moyenne lignes "
        f"{df.couverture_lignes.mean():.1%}, branches {df.couverture_branches.mean():.1%} -> {chemin}"
    )
    if not ok.all():
        for l in lignes:
            if not (l["passe_sur_correct"] and l["echoue_sur_buggee"]):
                console.print(f"[red]{l['task_id']}[/red] {l['erreur']}")
        raise typer.Exit(1)


if __name__ == "__main__":
    typer.run(main)
