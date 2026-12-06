"""Tâches telles que les VOIENT les agents : HumanEvalPack (Python) et la cible d'intégration.

Règle 7 : `buggy_solution` n'est jamais chargé ici. On ne sélectionne que les
colonnes autorisées ; la vérité terrain (solution buggée, tests d'origine) est
dans eval/verite_terrain.py, réservé au code d'évaluation.
Cible d'intégration (étape 8) : seuls le code du service et sa spécification
(SPEC.md) sont lus ; les patchs de bugs et la suite de référence ne le sont
que par eval/cible.py.
"""

import json
from functools import lru_cache
from typing import Literal

from pydantic import BaseModel

from testgen import config

DATASET = "bigcode/humanevalpack"
COLONNES_AUTORISEES = ["task_id", "prompt", "canonical_solution", "entry_point"]


class Tache(BaseModel):
    task_id: str       # ex. "HumanEval_0"
    entry_point: str   # nom de la fonction à tester
    spec: str          # prompt : imports, signature et docstring (la spécification)
    source: str        # code correct : prompt + canonical_solution
    mode: Literal["unitaire", "integration"] = "unitaire"   # integration : tests HTTP d'un service


# Cibles d'intégration : task_id -> (dossier, fichier du service, fonction d'entrée).
CIBLES = {"library_api": (config.RACINE / "targets" / "library_api", "library_api.py", "creer_app")}


def id_humaneval(task_id_dataset: str) -> str:
    """'Python/0' -> 'HumanEval_0'."""
    return "HumanEval_" + task_id_dataset.split("/")[1]


@lru_cache(maxsize=1)
def _lignes_autorisees() -> dict[str, dict]:
    from datasets import load_dataset

    ds = load_dataset(DATASET, "python", split="test").select_columns(COLONNES_AUTORISEES)
    return {id_humaneval(r["task_id"]): r for r in ds}


def charger_cible(task_id: str) -> Tache:
    dossier, fichier, entree = CIBLES[task_id]
    return Tache(task_id=task_id, entry_point=entree, mode="integration",
                 spec=(dossier / "SPEC.md").read_text(encoding="utf-8"),
                 source=(dossier / fichier).read_text(encoding="utf-8"))


def charger_tache(task_id: str) -> Tache:
    if task_id in CIBLES:
        return charger_cible(task_id)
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
    """Charge les tâches de la partie 'dev' ou 'test' (HumanEval), ou 'cible' (service d'intégration)."""
    if partie == "cible":
        return [charger_cible(t) for t in CIBLES]
    return [charger_tache(t) for t in lire_split()[partie]]
