"""Tests du bac à sable (étape 1). Nécessitent Docker et l'image testgen-sandbox."""

import pytest

from testgen import sandbox
from testgen.exemples import HUMANEVAL_0_SOURCE, HUMANEVAL_0_TESTS_MANUELS

pytestmark = pytest.mark.docker


@pytest.fixture(scope="module", autouse=True)
def image():
    try:
        if not sandbox.image_presente():
            sandbox.construire_image()
    except Exception as exc:  # Docker absent ou arrêté
        pytest.skip(f"Docker indisponible : {exc}")


def tous_passent(res: sandbox.ResultatSandbox) -> bool:
    return all(t.statut == "passed" for r in res.runs for t in r.tests) and bool(res.runs[0].tests)


def test_humaneval0_tests_manuels_et_couverture():
    res = sandbox.run_in_sandbox(HUMANEVAL_0_SOURCE, HUMANEVAL_0_TESTS_MANUELS, repeats=3)
    assert res.erreur == ""
    assert len(res.runs) == 3
    assert tous_passent(res)
    assert res.statut_test("test_liste_vide_renvoie_faux") == ["passed"] * 3
    c = res.couverture
    assert c.lignes_totales > 0 and c.branches_totales > 0
    assert c.taux_lignes == 1.0 and c.taux_branches == 1.0


def test_couverture_partielle_signale_les_branches_manquantes():
    # Un seul test qui ne passe jamais par « return True » : il doit manquer des branches.
    tests = (
        "from solution import has_close_elements\n\n"
        "def test_vide():\n    assert has_close_elements([], 1.0) is False\n"
    )
    res = sandbox.run_in_sandbox(HUMANEVAL_0_SOURCE, tests)
    assert tous_passent(res)
    assert res.couverture.taux_branches < 1.0
    assert res.couverture.branches_manquantes
    assert res.couverture.lignes_manquantes


def test_test_faux_est_signale_failed():
    tests = (
        "from solution import has_close_elements\n\n"
        "def test_faux():\n    assert has_close_elements([1.0, 1.1], 0.5) is False\n"
    )
    res = sandbox.run_in_sandbox(HUMANEVAL_0_SOURCE, tests)
    assert res.statut_test("test_faux") == ["failed"]
    assert "AssertionError" in res.runs[0].tests[0].message or "assert" in res.runs[0].tests[0].message


def test_reseau_coupe():
    tests = '''import socket
import pytest


def test_connexion_tcp_impossible():
    with pytest.raises(OSError):
        socket.create_connection(("1.1.1.1", 53), timeout=3)


def test_resolution_dns_impossible():
    with pytest.raises(OSError):
        socket.getaddrinfo("example.com", 80)


def test_seule_interface_loopback():
    noms = [nom for _, nom in socket.if_nameindex()]
    assert noms == ["lo"]
'''
    res = sandbox.run_in_sandbox("", tests, coverage=False)
    assert res.erreur == ""
    assert tous_passent(res), res.runs[0].sortie


def test_utilisateur_non_root_et_fichiers_en_lecture_seule():
    tests = '''import os
import pathlib
import pytest


def test_non_root():
    assert os.getuid() != 0


def test_racine_en_lecture_seule():
    with pytest.raises(OSError):
        pathlib.Path("/etc/piege").write_text("x")


def test_runner_en_lecture_seule():
    with pytest.raises(OSError):
        pathlib.Path("/opt/runner/run.py").write_text("x")


def test_work_inscriptible():
    pathlib.Path("/work/ok.txt").write_text("x")


def test_aucun_secret_dans_l_environnement():
    assert "GEMINI_API_KEY" not in os.environ
    assert "TESTGEN_PAYLOAD" not in os.environ  # retiré par le runner avant pytest
'''
    res = sandbox.run_in_sandbox("", tests, coverage=False)
    assert tous_passent(res), res.runs[0].sortie


def test_timeout_par_test_de_5_secondes():
    tests = '''def test_boucle_infinie():
    while True:
        pass


def test_normal():
    assert True
'''
    res = sandbox.run_in_sandbox("", tests, coverage=False)
    assert res.statut_test("test_boucle_infinie") == ["failed"]
    assert "Timeout" in res.runs[0].tests[0].message
    assert res.statut_test("test_normal") == ["passed"]


def test_delai_global_du_conteneur():
    # Boucle infinie à l'import du module : pytest-timeout ne s'applique pas,
    # c'est le délai global du conteneur qui doit couper.
    source = "while True:\n    pass\n"
    tests = "import solution\n\ndef test_x():\n    assert True\n"
    res = sandbox.run_in_sandbox(source, tests, timeout_s=8)
    assert res.delai_depasse
