"""Exemple fixe pour vérifier le socle : HumanEval/0 (has_close_elements).

Recopié de bigcode/humanevalpack (prompt + canonical_solution). À partir de
l'étape 2, les tâches sont chargées depuis le jeu de données.
"""

HUMANEVAL_0_SOURCE = '''from typing import List


def has_close_elements(numbers: List[float], threshold: float) -> bool:
    """ Check if in given list of numbers, are any two numbers closer to each other than
    given threshold.
    >>> has_close_elements([1.0, 2.0, 3.0], 0.5)
    False
    >>> has_close_elements([1.0, 2.8, 3.0, 4.0, 5.0, 2.0], 0.3)
    True
    """
    for idx, elem in enumerate(numbers):
        for idx2, elem2 in enumerate(numbers):
            if idx != idx2:
                distance = abs(elem - elem2)
                if distance < threshold:
                    return True

    return False
'''

# Tests écrits à la main (pas par un LLM) pour valider le bac à sable.
HUMANEVAL_0_TESTS_MANUELS = '''from solution import has_close_elements


def test_deux_elements_proches_renvoie_vrai():
    assert has_close_elements([1.0, 2.8, 3.0, 4.0, 5.0, 2.0], 0.3) is True


def test_aucun_element_proche_renvoie_faux():
    assert has_close_elements([1.0, 2.0, 3.0], 0.5) is False


def test_liste_vide_renvoie_faux():
    assert has_close_elements([], 1.0) is False
'''
