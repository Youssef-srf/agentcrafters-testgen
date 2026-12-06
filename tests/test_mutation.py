"""Tests de l'étape 3 : génération des mutants et analyse de mutation."""

import ast

import pytest

from testgen.exemples import HUMANEVAL_0_SOURCE, HUMANEVAL_0_TESTS_MANUELS
from testgen.mutation import OPERATEURS, analyser_mutation, generer_mutants

CODE_TOUS_OPERATEURS = '''def f(a, b):
    if a < b and not a:
        return a + 1
    return False
'''


def test_les_six_operateurs_produisent_des_mutants():
    operateurs = {m.operateur for m in generer_mutants(CODE_TOUS_OPERATEURS)}
    assert operateurs == set(OPERATEURS)


def test_mutants_valides_uniques_et_differents_de_l_original():
    mutants = generer_mutants(HUMANEVAL_0_SOURCE)
    assert mutants
    empreintes = {ast.dump(ast.parse(HUMANEVAL_0_SOURCE))}
    for m in mutants:
        empreinte = ast.dump(ast.parse(m.source))  # syntaxe valide
        assert empreinte not in empreintes         # ni original ni doublon
        empreintes.add(empreinte)
        assert m.diff.startswith("--- original")


def test_une_seule_ligne_modifiee_et_numerotation_conservee():
    for m in generer_mutants(HUMANEVAL_0_SOURCE):
        avant, apres = HUMANEVAL_0_SOURCE.splitlines(), m.source.splitlines()
        assert len(avant) == len(apres)
        differences = [i + 1 for i, (x, y) in enumerate(zip(avant, apres)) if x != y]
        assert differences == [m.ligne]


def test_docstrings_annotations_et_fstrings_non_mutees():
    code = 'def f(x: "int") -> "str":\n    """doc"""\n    return f"{x}"\n'
    assert all(m.operateur == "retour" for m in generer_mutants(code))


def test_comparaison_inversee():
    mutants = generer_mutants("def f(a, b):\n    return a < b\n")
    assert any("a <= b" in m.source for m in mutants if m.operateur == "comparaison")


@pytest.mark.docker
def test_analyse_de_mutation_humaneval0():
    res = analyser_mutation(HUMANEVAL_0_SOURCE, HUMANEVAL_0_TESTS_MANUELS)
    assert len(res.tueurs) == len(res.mutants)
    assert 0 < res.score <= 1
    # `return True` -> `return None` est forcément tué par le test qui attend True
    m = next(m for m in res.mutants if m.operateur == "retour" and "return True" in m.description)
    assert "test_deux_elements_proches_renvoie_vrai" in res.tueurs[m.id]


@pytest.mark.docker
def test_mutant_en_boucle_infinie_est_tue_par_delai():
    source = "def f(n):\n    i = 0\n    while i < n:\n        i += 1\n    return i\n"
    tests = "from solution import f\n\ndef test_f():\n    assert f(3) == 3\n"
    res = analyser_mutation(source, tests)
    # `i += 1` -> `i -= 1` boucle à l'infini : pytest-timeout (5 s) le coupe
    m = next(m for m in res.mutants if "i -= 1" in m.source)
    assert res.tueurs[m.id]
