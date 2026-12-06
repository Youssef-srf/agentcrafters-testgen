"""Tests de l'étape 6 : filtre (règle 5), Plan, graphes D / E / chaîne avec un LLM simulé."""

import pytest
from pydantic import ValidationError

from testgen import graph
from testgen.agents import analyste, critique, generateur, superviseur
from testgen.agents.executeur import Apport, ExecReport
from testgen.exemples import HUMANEVAL_0_SOURCE
from testgen.filtre import EtatSuite, decider
from testgen.schemas import (GeneratedTest, ListeIntentions, Plan, Repair, Rubric, SuiteGeneree,
                             TestIntent)
from testgen.tasks import Tache


def fabriquer(nom, corps):
    return GeneratedTest(nom=nom, intention="vérifie", code=f"def {nom}():\n    {corps}\n")


VIDE = fabriquer("test_vide", "assert has_close_elements([], 1.0) is False")
PROCHES = fabriquer("test_proches", "assert has_close_elements([1.0, 1.1], 0.5) is True")
LOIN = fabriquer("test_loin", "assert has_close_elements([1.0, 9.0], 0.5) is False")
FAUX = fabriquer("test_oracle_faux", "assert has_close_elements([1.0, 1.1], 0.5) is False")


def grille(n_vrais: int) -> Rubric:
    valeurs = [True] * n_vrais + [False] * (6 - n_vrais)
    noms = ["affirme_un_comportement", "oracle_issu_de_la_spec", "deterministe", "un_seul_comportement",
            "nom_descriptif", "pas_de_doublon"]
    return Rubric(**dict(zip(noms, valeurs)), commentaire="")


# --- Filtre : règle 5 (sans Docker) ---------------------------------------------------------
def rapport(**apports) -> ExecReport:
    statuts = {n: ["passed"] * 3 for n in apports}
    statuts["test_oracle_faux"] = ["failed"] * 3
    return ExecReport(statuts=statuts, valides=list(apports), apports=apports)


def test_filtre_applique_la_regle_5():
    r = rapport(
        test_vide=Apport(branches={(12, 19)}, mutants=set()),
        test_proches=Apport(branches={(12, 13), (16, 17)}, mutants={"m06"}),
        test_loin=Apport(branches={(12, 13)}, mutants=set()),   # rien de plus que test_proches
    )
    candidats = [VIDE, PROCHES, LOIN, FAUX]
    rubriques = {"test_vide": grille(4), "test_proches": grille(6), "test_loin": grille(6)}
    decisions, etat = decider(candidats, r, rubriques, EtatSuite())
    motifs = {d.nom: d.motif for d in decisions}
    assert [t.nom for t in etat.acceptes] == ["test_proches"]
    assert motifs["test_oracle_faux"] == "échoue sur le code correct"
    assert motifs["test_vide"].startswith("grille 4/6")
    assert motifs["test_loin"] == "aucune nouvelle branche ni nouveau mutant tué"


def test_filtre_sans_grille_pas_d_acceptation():
    r = rapport(test_vide=Apport(branches={(12, 19)}))
    decisions, etat = decider([VIDE], r, {}, EtatSuite())
    assert not etat.acceptes and decisions[0].motif == "non évalué par le critique"


def test_filtre_accepte_un_test_qui_tue_seulement_un_nouveau_mutant():
    deja = EtatSuite(acceptes=[PROCHES], apports={"test_proches": Apport(branches={(1, 2)}, mutants={"m01"})})
    r = rapport(test_proches=Apport(branches={(1, 2)}, mutants={"m01"}),
                test_loin=Apport(branches={(1, 2)}, mutants={"m02"}))
    decisions, etat = decider([LOIN], r, {"test_loin": grille(5)}, deja)
    assert decisions[0].accepte and decisions[0].mutants_gagnes == 1 and decisions[0].branches_gagnees == 0
    assert {t.nom for t in etat.acceptes} == {"test_proches", "test_loin"}


# --- Plan : registre fermé et ordre ----------------------------------------------------------
def test_plan_refuse_un_agent_hors_registre():
    with pytest.raises(ValidationError):
        Plan(etapes=["analyste", "deployeur"], justification="")


@pytest.mark.parametrize("etapes", [["generateur", "critique"], ["executeur"], ["critique"]])
def test_plan_refuse_un_ordre_incoherent(etapes):
    with pytest.raises(ValidationError):
        Plan(etapes=etapes, justification="")


# --- Graphes avec LLM simulé (Docker) -------------------------------------------------------------
TACHE = Tache(task_id="HumanEval_0", entry_point="has_close_elements", spec="", source=HUMANEVAL_0_SOURCE)


@pytest.fixture
def faux_llm(monkeypatch):
    """Remplace appeler_structure dans chaque agent ; enregistre les prompts reçus."""
    prompts: list[tuple[str, str]] = []
    lots = [[VIDE, FAUX], [PROCHES, LOIN]]

    def faux(agent, prompt, schema, *, budget=None, **_):
        if budget is not None:
            budget.consommer(agent)
        prompts.append((agent, prompt))
        if schema is Plan:
            return Plan(etapes=["analyste", "generateur", "executeur", "critique"], justification="standard")
        if schema is ListeIntentions:
            return ListeIntentions(intentions=[TestIntent(cible="cas limite", comportement="c", entree="[]",
                                                          attendu="False")])
        if schema is SuiteGeneree:
            return SuiteGeneree(tests=lots.pop(0) if lots else [VIDE])
        if schema is Rubric:
            return grille(6)
        if schema is Repair:
            return Repair(diagnostic="oracle faux", decision="abandonner")
        raise AssertionError(schema)

    for module in (superviseur, analyste, generateur, critique):
        monkeypatch.setattr(module, "appeler_structure", faux)
    return prompts


@pytest.mark.docker
def test_graphe_superviseur_E(faux_llm):
    res = graph.executer_graphe("E", TACHE)
    assert res.arret in {"objectifs", "sans_progres", "budget", "max_tours"}
    assert {t.nom for t in res.tests} <= {"test_vide", "test_proches", "test_loin"}
    assert "test_oracle_faux" not in {t.nom for t in res.tests}
    assert res.appels_llm <= 12
    # le LLM du superviseur n'est appelé qu'une fois par tour
    assert res.appels_par_agent["superviseur"] == len([h for h in res.historique if h["evenement"] == "plan"])
    assert res.appels_par_agent["superviseur"] <= res.tours
    filtres = [h for h in res.historique if h["evenement"] == "filtre"]
    assert any(d["accepte"] for h in filtres for d in h["decisions"])
    # E : l'analyste reçoit les mutants survivants
    assert any("Mutants survivants" in p for a, p in faux_llm if a == "analyste")


@pytest.mark.docker
def test_graphe_D_sans_mutants_dans_le_prompt(faux_llm):
    graph.executer_graphe("D", TACHE)
    prompts_analyste = [p for a, p in faux_llm if a == "analyste"]
    assert prompts_analyste and not any("Mutants survivants" in p for p in prompts_analyste)


@pytest.mark.docker
def test_chaine_lineaire_sans_superviseur(faux_llm):
    res = graph.executer_graphe("E-chaine", TACHE)
    assert "superviseur" not in res.appels_par_agent
    assert res.appels_llm <= 12 and res.tours >= 1
    assert res.suite_verte and res.score_mutation > 0
