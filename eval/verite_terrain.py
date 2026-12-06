"""Vérité terrain de HumanEvalPack : RÉSERVÉ À L'ÉVALUATION.

Règle 7 : la solution buggée n'est jamais visible des agents ni exposée par le
serveur MCP. Les tests d'origine non plus : ils servent de référence de
comparaison, les donner aux agents fausserait l'évaluation.
Aucun module de src/testgen ne doit importer ce fichier.
"""

import re
from functools import lru_cache

from testgen.tasks import DATASET, id_humaneval


@lru_cache(maxsize=1)
def _lignes() -> dict[str, dict]:
    from datasets import load_dataset

    ds = load_dataset(DATASET, "python", split="test")
    return {id_humaneval(r["task_id"]): r for r in ds}


def source_buggee(task_id: str) -> str:
    """Code buggé, avec le même prompt que le code correct (numéros de ligne alignés)."""
    r = _lignes()[task_id]
    return r["prompt"] + r["buggy_solution"]


def tests_origine(task_id: str) -> str:
    """Tests d'origine convertis en un fichier pytest.

    Le champ `test` contient `def check(f): assert ...` puis un appel `check(f)`
    au niveau du module. On retire cet appel et on l'enveloppe dans `test_origine`
    pour que pytest le collecte (et que pytest-timeout s'applique).
    """
    r = _lignes()[task_id]
    corps = re.sub(r"(?m)^check\(.*\)\s*$", "", r["test"]).strip("\n")
    return (
        f"{r['test_setup']}\n"
        "from solution import *  # noqa: F401,F403 (fonction testée et ses auxiliaires)\n\n\n"
        f"{corps}\n\n\n"
        "def test_origine():\n"
        f"    check({r['entry_point']})\n"
    )
