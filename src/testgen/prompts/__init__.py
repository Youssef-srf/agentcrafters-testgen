"""Gabarits de prompts (fichiers .md), remplis avec string.Template ($variable).

string.Template plutôt que str.format : le code Python contient des accolades.
Règle 8 : les prompts ne sont réglés que sur le jeu de développement.
Mode intégration (étape 8) : si `<nom>_integration.md` existe, il remplace `<nom>.md`
pour une tâche d'intégration ; les prompts des tâches HumanEval sont inchangés.
"""

from functools import lru_cache
from pathlib import Path
from string import Template

DOSSIER = Path(__file__).parent


@lru_cache(maxsize=None)
def _gabarit(nom: str) -> Template:
    return Template((DOSSIER / f"{nom}.md").read_text(encoding="utf-8"))


def nom_gabarit(nom: str, mode: str = "unitaire") -> str:
    variante = f"{nom}_{mode}"
    return variante if mode == "integration" and (DOSSIER / f"{variante}.md").exists() else nom


def charger(nom: str, /, *, mode: str = "unitaire", **variables) -> str:
    """Renvoie le prompt `nom` (ou sa variante du mode) rempli ; KeyError si une variable manque."""
    return _gabarit(nom_gabarit(nom, mode)).substitute(**variables)
