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
    with console.status(f"Construction de {sandbox.image_sandbox()}…"):
        sandbox.construire_image()
    console.print(f"[green]Image {sandbox.image_sandbox()} construite.[/green]")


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


@app.command("llm-ping")
def llm_ping(agent: str = "generateur") -> None:
    """Démo de l'étape 4 : deux appels identiques ; le second sort du cache."""
    from pydantic import BaseModel

    from testgen import llm
    from testgen.tracing import fichier_trace, lire_traces

    class Ping(BaseModel):
        fonction: str
        cas_limites: list[str]

    prompt = "Pour la fonction Python `has_close_elements(numbers, threshold)`, cite 3 cas limites à tester."
    budget = llm.Budget()
    for _ in range(2):
        r = llm.appeler_structure(agent, prompt, Ping, budget=budget)
    t = lire_traces(fichier_trace())[-2:]
    console.print(r.model_dump())
    console.print(f"Profil {config.profil_actif()}, agent {agent} -> {t[0]['modele']}")
    console.print(f"Appel 1 : cache={t[0]['cache']}, jetons={t[0]['jetons']}, {t[0]['duree_s']} s")
    console.print(f"Appel 2 : cache={t[1]['cache']}, {t[1]['duree_s']} s")
    console.print(f"Budget : {budget.appels}/{budget.max_appels} appels | trace -> {fichier_trace()}")


@app.command("mcp-demo")
def mcp_demo(task: str = "HumanEval_0") -> None:
    """Démo de l'étape 7 : serveur testlab lancé en stdio, tools/call sur les tests manuels."""
    from testgen import mcp_client
    from testgen.schemas import GeneratedTest

    outils = mcp_client.client()
    console.print(f"Tools du serveur : {outils.lister_outils()}")
    console.print(f"source://{task} : {len(outils.lire(f'source://{task}').splitlines())} lignes")
    tests = [GeneratedTest(nom="test_vide", intention="liste vide",
                           code="def test_vide():\n    assert has_close_elements([], 1.0) is False\n"),
             GeneratedTest(nom="test_proches", intention="deux éléments proches",
                           code="def test_proches():\n    assert has_close_elements([1.0, 1.1], 0.5) is True\n")]
    r = outils.appeler("run_tests", {"task_id": task, "tests": [t.model_dump() for t in tests]})
    console.print(f"run_tests : valides {r['rapport']['valides']}")
    lacunes = outils.appeler("get_coverage_gaps", {"task_id": task, "tests": [t.model_dump() for t in tests]})
    console.print(f"get_coverage_gaps : branches manquantes {lacunes['branches_manquantes']}")
    m = outils.appeler("run_mutants", {"task_id": task, "tests": [t.model_dump() for t in tests]})
    survivants = [x["description"] for x in m["mutants"] if not m["tueurs"][x["id"]]]
    console.print(f"run_mutants : score {m['score']:.0%}, survivants : {survivants}")


if __name__ == "__main__":
    app()
