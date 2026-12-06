"""Exécuteur-Validation : aucun LLM, et (règle 3) aucun conteneur lancé ici.

Tout passe par les tools du serveur MCP testlab :
- get_coverage_gaps + run_mutants (sans tests) -> totaux du module ;
- run_tests (avec couverture par test) -> statut x3 et apport propre des tests valides ;
- run_mutants -> mutants tués, test par test.
"""

from pydantic import BaseModel

from testgen import mcp_client
from testgen.execution import nom_fonction
from testgen.mutation import Mutant
from testgen.sandbox import Couverture
from testgen.schemas import GeneratedTest
from testgen.tasks import Tache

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


def mesurer_totaux(tache: Tache) -> Totaux:
    outils = mcp_client.client()
    lacunes = outils.appeler("get_coverage_gaps", {"task_id": tache.task_id})
    mutants = outils.appeler("run_mutants", {"task_id": tache.task_id})
    return Totaux(lignes=set(lacunes["lignes"]), branches={tuple(b) for b in lacunes["branches"]},
                  mutants=[Mutant(**m) for m in mutants["mutants"]])


def executer(tache: Tache, totaux: Totaux, acceptes: list[GeneratedTest], candidats: list[GeneratedTest],
             apports_connus: dict[str, Apport]) -> ExecReport:
    """Exécute acceptés + candidats ; mesure l'apport des nouveaux tests valides."""
    outils = mcp_client.client()
    noms_acceptes = {a.nom for a in acceptes}
    suite = acceptes + [c for c in candidats if c.nom not in noms_acceptes]
    a_mesurer = [t.nom for t in suite if t.nom not in apports_connus]
    r = outils.appeler("run_tests", {"task_id": tache.task_id, "tests": [t.model_dump() for t in suite],
                                     "couverture_par_test": a_mesurer})
    rapport = r["rapport"]
    valides = [t for t in suite if t.nom in rapport["valides"]]
    if not valides:
        return ExecReport(statuts=rapport["statuts"], messages=rapport["messages"])

    # Mutants tués, test par test (un mutant tué par délai dépassé n'est attribué à personne).
    m = outils.appeler("run_mutants", {"task_id": tache.task_id, "tests": [t.model_dump() for t in valides]})
    tues_par: dict[str, set[str]] = {t.nom: set() for t in valides}
    for mutant_id, tueurs in m["tueurs"].items():
        for nom in {nom_fonction(n) for n in tueurs}:
            if nom in tues_par:
                tues_par[nom].add(mutant_id)

    apports = {}
    for t in valides:
        if t.nom in apports_connus:
            lignes, branches = apports_connus[t.nom].lignes, apports_connus[t.nom].branches
        else:
            brut = r["par_test"].get(t.nom)
            c = Couverture.model_validate(brut) if brut else None
            lignes = set(c.lignes_executees) if c else set()
            branches = {tuple(b) for b in c.branches_executees} if c else set()
        apports[t.nom] = Apport(lignes=lignes & totaux.lignes, branches=branches & totaux.branches,
                                mutants=tues_par[t.nom])
    return ExecReport(statuts=rapport["statuts"], messages=rapport["messages"],
                      valides=[t.nom for t in valides], apports=apports)
