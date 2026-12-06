"""Interface en ligne de commande : `uv run testgen --help`."""

import typer
from rich.console import Console
from rich.table import Table

from testgen import config, sandbox

app = typer.Typer(help="AgentCrafters : génération et validation de tests pytest.", no_args_is_help=True)
console = Console()


@app.command("build-sandbox")
def build_sandbox() -> None:
    """Construit l'image Docker du bac à sable."""
    with console.status(f"Construction de {config.SANDBOX_IMAGE}…"):
        sandbox.construire_image()
    console.print(f"[green]Image {config.SANDBOX_IMAGE} construite.[/green]")


@app.command("check-sandbox")
def check_sandbox(repeats: int = 3) -> None:
    """Démo de l'étape 1 : tests manuels de HumanEval/0 exécutés dans le bac à sable."""
    from testgen.exemples import HUMANEVAL_0_SOURCE, HUMANEVAL_0_TESTS_MANUELS

    res = sandbox.run_in_sandbox(HUMANEVAL_0_SOURCE, HUMANEVAL_0_TESTS_MANUELS, repeats=repeats)
    if res.erreur:
        console.print(f"[red]Erreur : {res.erreur}[/red]")
        raise typer.Exit(1)

    table = Table(title="HumanEval/0 — tests manuels dans le bac à sable")
    table.add_column("test")
    table.add_column(f"statut x{repeats}")
    for t in res.runs[0].tests:
        table.add_row(t.nom, " ".join(res.statut_test(t.nom)))
    console.print(table)

    c = res.couverture
    console.print(
        f"Couverture lignes : {c.lignes_couvertes}/{c.lignes_totales} ({c.taux_lignes:.0%}) | "
        f"branches : {c.branches_couvertes}/{c.branches_totales} ({c.taux_branches:.0%})"
    )
    if c.branches_manquantes:
        console.print(f"Branches manquantes : {c.branches_manquantes}")


@app.command("mutants")
def mutants(task: str = typer.Argument("HumanEval_0"), diffs: bool = False) -> None:
    """Liste les mutants d'une tâche (génération seule, rien n'est exécuté)."""
    from testgen.mutation import generer_mutants
    from testgen.tasks import charger_tache

    liste = generer_mutants(charger_tache(task).source)
    table = Table(title=f"{len(liste)} mutants de {task}")
    for col in ("id", "opérateur", "modification"):
        table.add_column(col)
    for m in liste:
        table.add_row(m.id, m.operateur, m.description.split(" : ", 1)[1])
    console.print(table)
    if diffs:
        for m in liste:
            console.print(f"[bold]{m.id}[/bold]")
            console.print(m.diff, markup=False, highlight=False)


if __name__ == "__main__":
    app()
