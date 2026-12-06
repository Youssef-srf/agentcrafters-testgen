"""Tâches HumanEvalPack (Python) telles que les VOIENT les agents.

Règle 7 : `buggy_solution` n'est jamais chargé ici. On ne sélectionne que les
colonnes autorisées ; la vérité terrain (solution buggée, tests d'origine) est
dans eval/verite_terrain.py, réservé au code d'évaluation.
"""

import json
from functools import lru_cache

from pydantic import BaseModel

from testgen import config

DATASET = "bigcode/humanevalpack"
COLONNES_AUTORISEES = ["task_id", "prompt", "canonical_solution", "entry_point"]


class Tache(BaseModel):
    task_id: str       # ex. "HumanEval_0"
    entry_point: str   # nom de la fonction à tester
    spec: str          # prompt : imports, signature et docstring (la spécification)
    source: str        # code correct : prompt + canonical_solution


def id_humaneval(task_id_dataset: str) -> str:
    """'Python/0' -> 'HumanEval_0'."""
    return "HumanEval_" + task_id_dataset.split("/")[1]


@lru_cache(maxsize=1)
def _lignes_autorisees() -> dict[str, dict]:
    from datasets import load_dataset

    ds = load_dataset(DATASET, "python", split="test").select_columns(COLONNES_AUTORISEES)
    return {id_humaneval(r["task_id"]): r for r in ds}


def charger_tache(task_id: str) -> Tache:
    r = _lignes_autorisees()[task_id]
    return Tache(
        task_id=task_id,
        entry_point=r["entry_point"],
        spec=r["prompt"],
        source=r["prompt"] + r["canonical_solution"],
    )


def lire_split() -> dict[str, list[str]]:
    """Découpage figé dev/test produit par eval/split.py."""
    return json.loads(config.FICHIER_SPLIT.read_text(encoding="utf-8"))


def charger_taches(partie: str) -> list[Tache]:
    """Charge les tâches de la partie 'dev' ou 'test'."""
    return [charger_tache(t) for t in lire_split()[partie]]
