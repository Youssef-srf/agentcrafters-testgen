"""Tests de l'étape 5 : schémas, exécution d'une suite, configurations A/B/C (générateur simulé)."""

import pytest
from pydantic import ValidationError

from testgen import configurations
from testgen.configurations import decrire_couverture, renommer_collisions
from testgen.exemples import HUMANEVAL_0_SOURCE
from testgen.execution import executer_suite
from testgen.sandbox import Couverture
from testgen.schemas import GeneratedTest, SuiteGeneree
from testgen.tasks import Tache


def fabriquer(nom, corps, intention="vérifie"):
    return GeneratedTest(nom=nom, intention=intention, code=f"def {nom}():\n    {corps}\n")


JUSTE = fabriquer("test_proches", "assert has_close_elements([1.0, 1.1], 0.5) is True")
FAUX = fabriquer("test_oracle_faux", "assert has_close_elements([1.0, 1.1], 0.5) is False")
VIDE = fabriquer("test_vide", "assert has_close_elements([], 1.0) is False")
LOIN = fabriquer("test_loin", "assert has_close_elements([1.0, 9.0], 0.5) is False")


# --- Schémas ----------------------------------------------------------------------
@pytest.mark.parametrize("code, motif", [
    ("def test_x(:\n    assert 1\n", "invalide"),
    ("import os\ndef test_x():\n    assert 1\n", "exactement UNE fonction"),
    ("def test_y():\n    assert 1\n", "s'appelle test_y"),
    ("def test_x():\n    print(1)\n", "ne vérifie rien"),
])
def test_generated_test_refuse_les_formes_invalides(code, motif):
    with pytest.raises(ValidationError, match=motif):
        GeneratedTest(nom="test_x", intention="i", code=code)


def test_nom_doit_commencer_par_test():
    with pytest.raises(ValidationError, match="commencer par test_"):
        GeneratedTest(nom="verifie_x", intention="i", code="def verifie_x():\n    assert 1\n")


def test_pytest_raises_et_parametrize_acceptes():
    GeneratedTest(nom="test_x", intention="i",
                  code="@pytest.mark.parametrize('a', [1, 2])\ndef test_x(a):\n    with pytest.raises(ValueError):\n        int('z')\n")


def test_suite_refuse_les_doublons():
    with pytest.raises(ValidationError, match="en double"):
        SuiteGeneree(tests=[JUSTE, JUSTE])


def test_renommage_des_collisions():
    (t,) = renommer_collisions([JUSTE], {"test_proches"}, tour=2)
    assert t.nom == "test_proches_t2" and "def test_proches_t2(" in t.code


def test_description_de_la_couverture():
    c = Couverture(lignes_couvertes=8, lignes_totales=9, branches_couvertes=6, branches_totales=8,
                   lignes_manquantes=[17], branches_manquantes=[[16, 17], [12, -10]])
    texte = decrire_couverture(HUMANEVAL_0_SOURCE, c)
    assert "ligne 17 : `return True`" in texte
    assert "ligne 16 (`if distance < threshold:`) -> ligne 17" in texte
    assert "sortie de la fonction" in texte


# --- Exécution (Docker) ------------------------------------------------------------------
@pytest.mark.docker
def test_executer_suite_garde_les_tests_3_sur_3_et_mesure_sans_les_faux():
    parametre = GeneratedTest(nom="test_param", intention="i", code=(
        "@pytest.mark.parametrize('xs, attendu', [([1.0, 1.1], True), ([1.0, 1.1], False)])\n"
        "def test_param(xs, attendu):\n    assert has_close_elements(xs, 0.5) is attendu\n"))
    rapport = executer_suite(HUMANEVAL_0_SOURCE, [JUSTE, FAUX, VIDE, parametre])
    assert rapport.valides == ["test_proches", "test_vide"]  # le paramétré a un cas faux : rejeté
    assert rapport.statuts["test_oracle_faux"] == ["failed"] * 3
    assert "assert" in rapport.messages["test_oracle_faux"]
    assert rapport.couverture is not None and rapport.mutation is not None
    assert 0 < rapport.score_mutation < 1


@pytest.mark.docker
def test_erreur_de_collecte_isolee_au_test_fautif():
    casse = GeneratedTest(nom="test_casse", intention="i",
                          code="@inconnu.decorateur\ndef test_casse():\n    assert True\n")
    rapport = executer_suite(HUMANEVAL_0_SOURCE, [JUSTE, casse], mutation=False)
    assert rapport.valides == ["test_proches"]


# --- Configurations avec générateur simulé -----------------------------------------
TACHE = Tache(task_id="HumanEval_0", entry_point="has_close_elements", spec="", source=HUMANEVAL_0_SOURCE)


@pytest.fixture
def generateur(monkeypatch):
    """Remplace les appels LLM : 1er tour -> [JUSTE, FAUX] ; tours suivants -> la liste fournie."""
    tours = {"suivants": []}

    def initial(tache, budget, repetition):
        budget.consommer("generateur")
        return SuiteGeneree(tests=[JUSTE, FAUX])

    def reflexion(tache, valides, echecs, rapport, budget, repetition):
        budget.consommer("generateur")
        tours.setdefault("echecs_vus", []).append([t.nom for t, _ in echecs])
        return SuiteGeneree(tests=tours["suivants"].pop(0) if tours["suivants"] else [JUSTE])

    monkeypatch.setattr(configurations, "generer_initial", initial)
    monkeypatch.setattr(configurations, "generer_reflexion", reflexion)
    return tours


@pytest.mark.docker
def test_A_livre_tout_et_B_filtre(generateur):
    a = configurations.configuration_A(TACHE)
    b = configurations.configuration_B(TACHE)
    assert len(a.tests) == 2 and not a.suite_verte
    assert [t.nom for t in b.tests] == ["test_proches"] and b.suite_verte
    assert a.score_mutation == b.score_mutation  # mesurés tous deux sur les tests valides
    assert a.appels_llm == b.appels_llm == 1


@pytest.mark.docker
def test_C_renvoie_les_echecs_et_s_arrete_sans_progres(generateur):
    generateur["suivants"] = [[VIDE, LOIN]]  # tour 2 : progrès ; tours 3 et 4 : rien de neuf
    c = configurations.configuration_C(TACHE)
    assert generateur["echecs_vus"][0] == ["test_oracle_faux"]  # retour externe au tour 2
    assert c.arret == "sans_progres" and c.tours == 4
    assert {t.nom for t in c.tests} >= {"test_proches", "test_vide", "test_loin"}
    assert c.historique[1]["branches"] >= c.historique[0]["branches"]
