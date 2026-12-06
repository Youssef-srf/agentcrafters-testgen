"""Démo de l'étape 3 : score de mutation des tests d'origine sur une partie.

Usage : uv run python -m eval.mutation_origine --partie dev
Écrit results/mutation_origine_<partie>.csv (une ligne par tâche) et
results/mutation_origine_<partie>_survivants.json (diffs des mutants survivants).
"""

import json
import time
from concurrent.futures import ThreadPoolExecutor

import pandas as pd
import typer
from rich.console import Console
from rich.table import Table

from eval.verite_terrain import tests_origine
from testgen import config
from testgen.mutation import OPERATEURS, analyser_mutation
from testgen.tasks import charger_taches

console = Console()


def analyser(tache) -> tuple[dict, list[dict]]:
    debut = time.monotonic()
    res = analyser_mutation(tache.source, tests_origine(tache.task_id), tests_valides={"test_origine"})
    ligne = {
        "task_id": tache.task_id,
        "mutants": len(res.mutants),
        "tues": len(res.tues),
        "score": round(res.score, 3),
        "duree_s": round(time.monotonic() - debut, 1),
    }
    for op, (tues, total) in res.score_par_operateur().items():
        ligne[f"{op}_tues"], ligne[f"{op}_total"] = tues, total
    survivants = [{"task_id": tache.task_id, **m.model_dump(exclude={"source"})} for m in res.survivants]
    return ligne, survivants


def main(partie: str = "dev", workers: int = 4) -> None:
    taches = charger_taches(partie)
    with console.status(f"Analyse de mutation de {len(taches)} tâches ({partie})…"):
        with ThreadPoolExecutor(max_workers=workers) as pool:
            sorties = list(pool.map(analyser, taches))
    lignes = [l for l, _ in sorties]
    survivants = [s for _, ss in sorties for s in ss]

    df = pd.DataFrame(lignes)
    config.DOSSIER_RESULTATS.mkdir(exist_ok=True)
    chemin = config.DOSSIER_RESULTATS / f"mutation_origine_{partie}.csv"
    df.to_csv(chemin, index=False)
    (config.DOSSIER_RESULTATS / f"mutation_origine_{partie}_survivants.json").write_text(
        json.dumps(survivants, indent=2, ensure_ascii=False), encoding="utf-8")

    table = Table(title=f"Score de mutation des tests d'origine — partie {partie}")
    for col in ("task_id", "mutants", "tués", "score", "durée"):
        table.add_column(col, justify="right")
    for l in lignes:
        table.add_row(l["task_id"], str(l["mutants"]), str(l["tues"]), f"{l['score']:.0%}", f"{l['duree_s']} s")
    console.print(table)

    par_op = Table(title="Par opérateur (toutes tâches)")
    for col in ("opérateur", "tués / total", "score"):
        par_op.add_column(col, justify="right")
    for op in OPERATEURS:
        tues, total = df[f"{op}_tues"].sum(), df[f"{op}_total"].sum()
        par_op.add_row(op, f"{tues} / {total}", f"{tues / total:.0%}" if total else "-")
    console.print(par_op)

    console.print(
        f"Global : {df.tues.sum()} / {df.mutants.sum()} mutants tués "
        f"({df.tues.sum() / df.mutants.sum():.1%}) ; score moyen par tâche {df.score.mean():.1%} ; "
        f"{len(survivants)} survivants -> {chemin}"
    )


if __name__ == "__main__":
    typer.run(main)
