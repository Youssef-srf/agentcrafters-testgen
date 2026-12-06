"""Traces JSONL (règle 9) : une ligne par appel LLM ou par appel d'outil.

Chaque ligne : horodatage, agent, type (llm | outil), entrée, sortie brute,
modèle, jetons, plus des champs libres (cache, tentative, durée…).
Le fichier courant est porté par une ContextVar : des tâches lancées en
parallèle (un fil par tâche) écrivent chacune dans leur propre fichier.
Règle 10 : la clé API est masquée si jamais elle apparaissait dans un champ.
"""

import json
import threading
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
from pathlib import Path

from testgen import config

_fichier_courant: ContextVar[Path | None] = ContextVar("fichier_trace", default=None)
_verrou = threading.Lock()


def _fichier_par_defaut() -> Path:
    return config.DOSSIER_TRACES / f"session_{datetime.now():%Y%m%d}.jsonl"


@contextmanager
def trace_vers(chemin: Path | str):
    """Toutes les traces écrites dans ce bloc vont dans `chemin`."""
    jeton = _fichier_courant.set(Path(chemin))
    try:
        yield Path(chemin)
    finally:
        _fichier_courant.reset(jeton)


def fichier_trace() -> Path:
    return _fichier_courant.get() or _fichier_par_defaut()


def _masquer(texte: str) -> str:
    cle = config.gemini_api_key()
    return texte.replace(cle, "***") if cle else texte


def tracer(
    agent: str,
    type_appel: str,
    entree,
    sortie_brute,
    modele: str | None = None,
    jetons: dict | None = None,
    **extra,
) -> None:
    """Ajoute une ligne au fichier de trace courant."""
    ligne = {
        "horodatage": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
        "agent": agent,
        "type": type_appel,
        "modele": modele,
        "entree": entree,
        "sortie_brute": sortie_brute,
        "jetons": jetons or {},
        **extra,
    }
    texte = _masquer(json.dumps(ligne, ensure_ascii=False, default=str))
    chemin = fichier_trace()
    chemin.parent.mkdir(parents=True, exist_ok=True)
    with _verrou, chemin.open("a", encoding="utf-8") as f:
        f.write(texte + "\n")


def lire_traces(chemin: Path | str) -> list[dict]:
    return [json.loads(l) for l in Path(chemin).read_text(encoding="utf-8").splitlines() if l.strip()]
