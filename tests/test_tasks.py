"""Tests de l'étape 2 : données, découpage, cloisonnement de la vérité terrain."""

import ast
from pathlib import Path

import pytest

from eval.split import decouper, sous_ensemble_final
from eval.verite_terrain import source_buggee
from eval.verite_terrain import tests_origine as lire_tests_origine
from testgen import config, sandbox
from testgen.tasks import COLONNES_AUTORISEES, Tache, charger_tache, lire_split


def test_split_fige_et_reproductible():
    split = lire_split()
    assert {k: v for k, v in split.items() if k != "test30"} == decouper(42)  # fichier versionné = graine 42
    assert len(split["dev"]) == 40 and len(split["test"]) == 60
    assert not set(split["dev"]) & set(split["test"])
    # campagne finale : 30 tâches de test, tirées avec la graine 42, figées
    assert split["test30"] == sous_ensemble_final(split["test"]) and set(split["test30"]) <= set(split["test"])


def test_tache_ne_contient_pas_la_solution_buggee():
    assert set(Tache.model_fields) == {"task_id", "entry_point", "spec", "source", "mode"}
    tache = charger_tache("HumanEval_0")
    assert tache.source != source_buggee("HumanEval_0")
    assert tache.source.startswith(tache.spec)
    ast.parse(tache.source)


def test_aucun_module_testgen_n_importe_la_verite_terrain():
    for fichier in (config.RACINE / "src" / "testgen").rglob("*.py"):
        arbre = ast.parse(Path(fichier).read_text(encoding="utf-8"))
        for noeud in ast.walk(arbre):
            if isinstance(noeud, ast.ImportFrom):
                assert not (noeud.module or "").startswith("eval"), fichier
            elif isinstance(noeud, ast.Import):
                assert not any(a.name.startswith("eval") for a in noeud.names), fichier
    assert "buggy_solution" not in COLONNES_AUTORISEES


def test_conversion_des_tests_d_origine():
    code = lire_tests_origine("HumanEval_0")
    arbre = ast.parse(code)
    fonctions = [n.name for n in arbre.body if isinstance(n, ast.FunctionDef)]
    assert fonctions == ["check", "test_origine"]
    # plus aucun appel check(...) au niveau du module
    assert not any(isinstance(n, ast.Expr) for n in arbre.body)


@pytest.mark.docker
@pytest.mark.parametrize("task_id", ["HumanEval_0", "HumanEval_38"])
def test_tests_d_origine_separent_correct_et_buggee(task_id):
    tache = charger_tache(task_id)
    tests = lire_tests_origine(task_id)
    correct = sandbox.run_in_sandbox(tache.source, tests)
    buggee = sandbox.run_in_sandbox(source_buggee(task_id), tests, coverage=False)
    assert correct.statut_test("test_origine") == ["passed"]
    assert buggee.statut_test("test_origine") != ["passed"]
