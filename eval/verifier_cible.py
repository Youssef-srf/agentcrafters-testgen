"""Démo de l'étape 8 : la cible d'intégration et ses 5 bugs injectés.

Pour la suite de référence (écrite à la main, équivalent des tests d'origine) :
1. elle passe 3 fois sur 3 sur le service correct ; couverture lignes / branches ;
2. score de mutation (6 opérateurs) ;
3. chaque bug injecté est détecté (au moins un test échoue sur la version buggée).

Sorties : results/verification_cible.csv (une ligne par bug) et
results/mutation_origine_cible.csv : la ligne « origine » des tableaux de campagne (--partie cible).

Usage : uv run python -m eval.verifier_cible
"""

import pandas as pd
import typer
from rich.console import Console
from rich.table import Table

from eval.cible import CIBLES, description_bug, tests_reference, versions_buggees
from testgen import config, sandbox
from testgen.execution import nom_fonction
from testgen.mutation import analyser_mutation
from testgen.tasks import charger_cible

console = Console()


def main(task_id: str = "library_api", mutation: bool = True) -> None:
    tache = charger_cible(task_id)
    tests = tests_reference()
    res = sandbox.run_in_sandbox(tache.source, tests, repeats=config.NB_EXECUTIONS_VALIDATION)
    if res.erreur:
        raise SystemExit(f"la suite de référence ne s'exécute pas : {res.erreur}")
    passe = all(t.statut == "passed" for run in res.runs for t in run.tests)
    c = res.couverture
    console.print(f"Suite de référence sur le service correct : {len(res.runs[0].tests)} cas, "
                  f"{'3/3 verts' if passe else '[red]ÉCHECS[/red]'} ; lignes {c.taux_lignes:.1%}, "
                  f"branches {c.taux_branches:.1%} (manquantes : {c.lignes_manquantes}, {c.branches_manquantes})")

    score = None
    if mutation:
        m = analyser_mutation(tache.source, tests)
        score = m.score
        console.print(f"Mutation : {len(m.tues)}/{len(m.mutants)} mutants tués ({m.score:.1%}) ; "
                      f"par opérateur : { {k: f'{t}/{n}' for k, (t, n) in m.score_par_operateur().items()} }")
        pd.DataFrame([{"task_id": task_id, "mutants": len(m.mutants), "tues": len(m.tues), "score": m.score}]) \
            .to_csv(config.DOSSIER_RESULTATS / "mutation_origine_cible.csv", index=False)

    dossier = CIBLES[task_id][0] / "bugs"
    table = Table(title=f"Bugs injectés dans {task_id}")
    for e in ["bug", "description", "détecté", "tests en échec"]:
        table.add_column(e)
    lignes = []
    for bug, source in versions_buggees(task_id).items():
        r = sandbox.run_in_sandbox(source, tests, coverage=False)
        echecs = sorted({nom_fonction(t.nom) for t in r.runs[0].tests if t.statut != "passed"}) if not r.erreur else []
        detecte = bool(r.erreur) or bool(echecs)
        table.add_row(bug, description_bug(dossier / f"{bug}.patch"), "oui" if detecte else "[red]non[/red]",
                      ", ".join(echecs) or r.erreur[:80])
        lignes.append({"task_id": task_id, "bug": bug, "passe_sur_correct": passe, "echoue_sur_buggee": detecte,
                       "couverture_lignes": c.taux_lignes, "couverture_branches": c.taux_branches,
                       "tests_en_echec": ";".join(echecs)})
    console.print(table)
    pd.DataFrame(lignes).to_csv(config.DOSSIER_RESULTATS / "verification_cible.csv", index=False)
    console.print(f"{sum(l['echoue_sur_buggee'] for l in lignes)}/{len(lignes)} bugs détectés ; "
                  f"écrit : results/verification_cible.csv" + (", results/mutation_origine_cible.csv" if score is not None else ""))


if __name__ == "__main__":
    typer.run(main)
