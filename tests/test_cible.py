"""Tests de l'étape 8 : cible d'intégration (service FastAPI), bugs injectés, mode intégration."""

import ast
import difflib

import pytest

from eval.cible import appliquer_patch, bugs_detectes, versions_buggees
from eval.cible import tests_reference as lire_tests_reference
from testgen import config, mcp_client, prompts, sandbox
from testgen.configurations import prompt_initial
from testgen.execution import IMPORT_CLIENT, assembler
from testgen.schemas import GeneratedTest
from testgen.tasks import charger_taches, charger_tache

PENALITE = GeneratedTest(nom="test_penalite_apres_quinze_jours", intention="retard d'un jour", code='''
def test_penalite_apres_quinze_jours():
    client = TestClient(creer_app())
    client.post("/livres", json={"titre": "Dune", "auteur": "Herbert", "annee": 1965, "exemplaires": 1})
    client.post("/membres", json={"nom": "Ada", "email": "ada@exemple.fr"})
    client.post("/emprunts", json={"livre_id": 1, "membre_id": 1})
    r = client.post("/emprunts/1/retour", json={"jours": 15})
    assert r.status_code == 200
    assert r.json()["retard"] == 1 and r.json()["penalite"] == pytest.approx(0.5)
''')
FAUX = GeneratedTest(nom="test_livre_inconnu_faux", intention="oracle faux", code='''
def test_livre_inconnu_faux():
    client = TestClient(creer_app())
    assert client.get("/livres/1").status_code == 200
''')


# --- Ce que voient les agents ------------------------------------------------------------------
def test_tache_cible_sans_bug_ni_reference():
    tache = charger_tache("library_api")
    assert tache.mode == "integration" and tache.entry_point == "creer_app"
    assert "POST /emprunts" in tache.spec
    ast.parse(tache.source)
    assert all(tache.source != bug for bug in versions_buggees().values())
    assert [t.task_id for t in charger_taches("cible")] == ["library_api"]


def test_aucun_module_testgen_ne_lit_les_bugs_ni_la_reference():
    for fichier in (config.RACINE / "src" / "testgen").rglob("*.py"):
        texte = fichier.read_text(encoding="utf-8")
        assert "tests_reference" not in texte and "bug_0" not in texte and '"bugs"' not in texte, fichier


# --- Bugs injectés -------------------------------------------------------------------------------
def test_cinq_bugs_d_une_ligne_chacun():
    correct = charger_tache("library_api").source
    bugs = versions_buggees()
    assert sorted(bugs) == [f"bug_0{i}" for i in range(1, 6)]
    for nom, source in bugs.items():
        ast.parse(source)
        diff = [l for l in difflib.ndiff(correct.splitlines(), source.splitlines()) if l[:1] in "+-"]
        assert len(diff) == 2, nom   # une ligne retirée, une ligne ajoutée


def test_patch_qui_ne_s_applique_pas():
    with pytest.raises(ValueError):
        appliquer_patch("a = 1\n", "@@ -1 +1 @@\n-b = 2\n+b = 3\n")


# --- Mode intégration du générateur -----------------------------------------------------------------
def test_prompts_du_mode_integration():
    assert "routes HTTP" in prompt_initial(charger_tache("library_api"))
    assert "TestClient(creer_app())" in prompts.charger("generateur_systeme", mode="integration")
    # les prompts HumanEval ne changent pas (cache et campagnes déjà faites)
    assert prompts.nom_gabarit("generateur_initial", "unitaire") == "generateur_initial"
    assert prompts.nom_gabarit("critique_grille", "integration") == "critique_grille"   # pas de variante


def test_en_tete_importe_le_client_seulement_s_il_sert():
    assert IMPORT_CLIENT in assembler([PENALITE])
    unitaire = GeneratedTest(nom="test_x", intention="i", code="def test_x():\n    assert True\n")
    assert IMPORT_CLIENT not in assembler([unitaire])


# --- Exécution (Docker) ----------------------------------------------------------------------------
@pytest.mark.docker
def test_reference_verte_et_detecte_les_cinq_bugs():
    tache = charger_tache("library_api")
    res = sandbox.run_in_sandbox(tache.source, lire_tests_reference(), repeats=1)
    assert not res.erreur and all(t.statut == "passed" for t in res.runs[0].tests)
    assert res.couverture.taux_branches == 1.0


@pytest.mark.docker
def test_tests_d_integration_par_mcp_et_bug_detecte():
    tache = charger_tache("library_api")
    rapport = mcp_client.executer_suite(tache, [PENALITE, FAUX], mutation=False)   # tools/call run_tests
    assert rapport.valides == ["test_penalite_apres_quinze_jours"]
    assert rapport.couverture.taux_lignes > 0.5
    detectes = bugs_detectes([PENALITE])
    assert detectes["bug_02"] and not detectes["bug_05"]   # la pénalité, pas l'email
