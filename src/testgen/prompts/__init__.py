"""Gabarits de prompts (fichiers .md), remplis avec string.Template ($variable).

string.Template plutôt que str.format : le code Python contient des accolades.
Règle 8 : les prompts ne sont réglés que sur le jeu de développement.
"""

from functools import lru_cache
from pathlib import Path
from string import Template

DOSSIER = Path(__file__).parent


@lru_cache(maxsize=None)
def _gabarit(nom: str) -> Template:
    return Template((DOSSIER / f"{nom}.md").read_text(encoding="utf-8"))


def charger(nom: str, **variables) -> str:
    """Renvoie le prompt `nom` rempli ; KeyError si une variable manque."""
    return _gabarit(nom).substitute(**variables)
