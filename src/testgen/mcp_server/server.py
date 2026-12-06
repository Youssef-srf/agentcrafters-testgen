"""Serveur MCP « testlab » (SDK mcp v2, classe MCPServer).

Règle 3 : toutes les actions sur le code passent par ce serveur ; l'orchestrateur
ne lance plus aucun conteneur lui-même.
Règle 7 : le serveur ne connaît que ce que voient les agents (tasks.py :
spécification et code correct). Aucune ressource ni aucun outil n'expose la
solution buggée ou les tests d'origine.

Tools (actions, exécutées dans le bac à sable Docker) :
  - get_coverage_gaps(task_id, tests) : lignes / branches du module et celles que la suite ne couvre pas
  - run_tests(task_id, tests, couverture_par_test) : statut x3 de chaque test, couverture, apport par test
  - run_mutants(task_id, tests) : mutants du module et tests qui tuent chacun d'eux
Resources (lecture seule) : source://{task_id}, spec://{task_id}
Prompts : generer_tests(task_id), critiquer_test(task_id, code_test)

Lancement : uv run python -m testgen.mcp_server.server   (transport stdio)
"""

from pydantic import BaseModel

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from testgen import prompts, sandbox
from testgen.configurations import MAX_TESTS, MIN_TESTS, numeroter
from testgen.execution import RapportSuite, assembler, executer_suite
from testgen.mutation import Mutant, analyser_mutation, generer_mutants
from testgen.schemas import GeneratedTest
from testgen.tasks import Tache, charger_tache

serveur = MCPServer(
    name="testlab",
    log_level="WARNING",
    instructions=(
        "Laboratoire de tests pour les tâches HumanEval (id 'HumanEval_<n>'). Les tests sont des fonctions pytest "
        "({nom, intention, code}) exécutées dans un bac à sable Docker isolé contre le code CORRECT de la tâche."
    ),
)


def _tache(task_id: str) -> Tache:
    try:
        return charger_tache(task_id)
    except KeyError as exc:
        raise ToolError(f"tâche inconnue : {task_id}") from exc


# --- Résultats structurés des tools ---------------------------------------------------
class Lacunes(BaseModel):
    task_id: str
    lignes: list[int]                  # toutes les lignes exécutables du module
    branches: list[list[int]]          # toutes les branches [départ, arrivée]
    valides: list[str]                 # tests de la suite qui passent 3/3
    lignes_manquantes: list[int]       # non couvertes par les tests valides
    branches_manquantes: list[list[int]]


class ResultatTests(BaseModel):
    task_id: str
    rapport: RapportSuite                          # statuts x3, messages, valides, couverture d'ensemble
    par_test: dict[str, sandbox.Couverture | None] = {}   # couverture de chaque test exécuté seul


class MutantResume(BaseModel):
    """Un mutant tel que le voient les agents : la modification et son diff, sans le code complet."""
    id: str
    operateur: str
    ligne: int
    description: str
    diff: str


class ResultatMutants(BaseModel):
    task_id: str
    mutants: list[MutantResume]
    tueurs: dict[str, list[str]]       # mutant -> tests qui le tuent (vide si aucun test fourni)
    score: float


def _totaux(source: str) -> sandbox.Couverture:
    """Un test qui importe seulement le module donne toutes les lignes et branches à couvrir."""
    res = sandbox.run_in_sandbox(source, "import solution  # noqa: F401\n\n\ndef test_import():\n    assert True\n")
    if res.couverture is None:
        raise RuntimeError(f"mesure impossible : {res.erreur}")
    return res.couverture


# --- Tools -----------------------------------------------------------------------------
@serveur.tool()
def get_coverage_gaps(task_id: str, tests: list[GeneratedTest] | None = None) -> Lacunes:
    """Lignes et branches du module de la tâche, et celles que les tests valides (3/3) ne couvrent pas."""
    tache = _tache(task_id)
    totaux = _totaux(tache.source)
    lignes = sorted(set(totaux.lignes_executees) | set(totaux.lignes_manquantes))
    branches = sorted(totaux.branches_executees + totaux.branches_manquantes)
    if not tests:
        return Lacunes(task_id=task_id, lignes=lignes, branches=branches, valides=[],
                       lignes_manquantes=lignes, branches_manquantes=branches)
    rapport = executer_suite(tache.source, tests, mutation=False)
    c = rapport.couverture if rapport.valides else None
    return Lacunes(
        task_id=task_id, lignes=lignes, branches=branches, valides=rapport.valides,
        lignes_manquantes=c.lignes_manquantes if c else lignes,
        branches_manquantes=c.branches_manquantes if c else branches,
    )


@serveur.tool()
def run_tests(task_id: str, tests: list[GeneratedTest], couverture_par_test: list[str] | None = None) -> ResultatTests:
    """Exécute les tests 3 fois sur le code correct. Un test est valide s'il passe 3/3.

    couverture_par_test : noms de tests valides dont on veut aussi la couverture propre (test exécuté seul).
    """
    tache = _tache(task_id)
    rapport = executer_suite(tache.source, tests, mutation=False)
    par_test = {}
    noms = [n for n in (couverture_par_test or []) if n in rapport.valides]
    if noms:
        valides = [t for t in tests if t.nom in rapport.valides]
        par_test = sandbox.run_couverture_par_test(tache.source, assembler(valides), noms)
    return ResultatTests(task_id=task_id, rapport=rapport, par_test=par_test)


@serveur.tool()
def run_mutants(task_id: str, tests: list[GeneratedTest] | None = None) -> ResultatMutants:
    """Mutants du module (6 opérateurs) et, si des tests sont fournis, les tests qui tuent chaque mutant.

    Les tests fournis doivent être valides (passer sur le code correct).
    """
    tache = _tache(task_id)
    if not tests:
        mutants = generer_mutants(tache.source)
        return ResultatMutants(task_id=task_id, mutants=[_resume(m) for m in mutants],
                               tueurs={m.id: [] for m in mutants}, score=0.0)
    res = analyser_mutation(tache.source, assembler(tests))
    return ResultatMutants(task_id=task_id, mutants=[_resume(m) for m in res.mutants], tueurs=res.tueurs,
                           score=res.score)


def _resume(m: Mutant) -> MutantResume:
    return MutantResume(**m.model_dump(exclude={"source"}))


# --- Resources (règle 7 : jamais la solution buggée) ------------------------------------
@serveur.resource("source://{task_id}", mime_type="text/x-python",
                  description="Code correct de la tâche (module `solution`)")
def source(task_id: str) -> str:
    return _tache(task_id).source


@serveur.resource("spec://{task_id}", mime_type="text/x-python",
                  description="Spécification : imports, signature et docstring")
def spec(task_id: str) -> str:
    return _tache(task_id).spec


# --- Prompts ------------------------------------------------------------------------------
@serveur.prompt(description="Prompt du générateur pour une tâche (configurations A, B, C)")
def generer_tests(task_id: str) -> str:
    tache = _tache(task_id)
    return prompts.charger("generateur_initial", entry_point=tache.entry_point, spec=tache.spec.strip(),
                           source_numerote=numeroter(tache.source), min_tests=MIN_TESTS, max_tests=MAX_TESTS)


@serveur.prompt(description="Prompt du critique : grille de pertinence d'un test qui passe")
def critiquer_test(task_id: str, code_test: str) -> str:
    tache = _tache(task_id)
    return prompts.charger("critique_grille", entry_point=tache.entry_point, spec=tache.spec.strip(),
                           source_numerote=numeroter(tache.source), tests_acceptes="(aucun)", code_test=code_test)


if __name__ == "__main__":
    serveur.run()  # stdio
