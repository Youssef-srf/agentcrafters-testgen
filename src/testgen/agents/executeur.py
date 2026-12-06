"""Exécuteur-Validation : aucun LLM, uniquement le bac à sable.

Pour la suite (tests acceptés + candidats du tour) :
- statut de chaque test x3 sur le code correct ;
- apport PROPRE de chaque test valide : lignes et branches qu'il exécute seul,
  mutants qu'il tue ;
- totaux du module (lignes, branches, mutants) pour calculer les lacunes.
"""

from pydantic import BaseModel

from testgen import sandbox
from testgen.execution import assembler, executer_suite, nom_fonction
from testgen.mutation import Mutant, generer_mutants
from testgen.schemas import GeneratedTest

Branche = tuple[int, int]


class Apport(BaseModel):
    """Ce qu'un test apporte à lui seul."""
    lignes: set[int] = set()
    branches: set[Branche] = set()
    mutants: set[str] = set()


class Totaux(BaseModel):
    """Lignes, branches et mutants du module testé (indépendants des tests)."""
    lignes: set[int]
    branches: set[Branche]
    mutants: list[Mutant]


class ExecReport(BaseModel):
    statuts: dict[str, list[str]] = {}   # test -> statut à chaque exécution
    messages: dict[str, str] = {}        # test -> message du premier échec
    valides: list[str] = []              # passent 3/3
    apports: dict[str, Apport] = {}      # tests valides -> apport propre


def mesurer_totaux(source: str) -> Totaux:
    """Un test qui ne fait qu'importer le module donne toutes les lignes et branches à couvrir."""
    res = sandbox.run_in_sandbox(source, "import solution  # noqa: F401\n\n\ndef test_import():\n    assert True\n")
    c = res.couverture
    lignes = set(c.lignes_executees) | set(c.lignes_manquantes) if c else set()
    branches = {tuple(b) for b in (c.branches_executees + c.branches_manquantes)} if c else set()
    return Totaux(lignes=lignes, branches=branches, mutants=generer_mutants(source))


def executer(source: str, totaux: Totaux, acceptes: list[GeneratedTest], candidats: list[GeneratedTest],
             apports_connus: dict[str, Apport]) -> ExecReport:
    """Exécute acceptés + candidats ; mesure l'apport des nouveaux tests valides."""
    suite = acceptes + [c for c in candidats if c.nom not in {a.nom for a in acceptes}]
    rapport = executer_suite(source, suite, mutation=False)
    valides = [t for t in suite if t.nom in rapport.valides]
    if not valides:
        return ExecReport(statuts=rapport.statuts, messages=rapport.messages)

    # Mutants tués, test par test (un mutant tué par délai dépassé n'est attribué à personne).
    from testgen.mutation import analyser_mutation
    mutation = analyser_mutation(source, assembler(valides), mutants=totaux.mutants)
    tues_par: dict[str, set[str]] = {t.nom: set() for t in valides}
    for mutant_id, tueurs in mutation.tueurs.items():
        for nom in {nom_fonction(n) for n in tueurs}:
            if nom in tues_par:
                tues_par[nom].add(mutant_id)

    # Couverture propre des tests dont on ne la connaît pas encore.
    a_mesurer = [t.nom for t in valides if t.nom not in apports_connus]
    couvertures = sandbox.run_couverture_par_test(source, assembler(valides), a_mesurer) if a_mesurer else {}
    apports = {}
    for t in valides:
        if t.nom in apports_connus:
            lignes, branches = apports_connus[t.nom].lignes, apports_connus[t.nom].branches
        else:
            c = couvertures.get(t.nom)
            lignes = set(c.lignes_executees) if c else set()
            branches = {tuple(b) for b in c.branches_executees} if c else set()
        apports[t.nom] = Apport(lignes=lignes & totaux.lignes, branches=branches & totaux.branches,
                                mutants=tues_par[t.nom])
    return ExecReport(statuts=rapport.statuts, messages=rapport.messages,
                      valides=[t.nom for t in valides], apports=apports)
