"""Configuration centrale : chemins, limites du bac à sable, modèles, seuils.

Tous les seuils sont fixés ici une fois pour toutes. Règle 8 : on ne les règle
que sur le jeu de développement, jamais sur le jeu de test.
"""

import os
from pathlib import Path

from dotenv import load_dotenv

RACINE = Path(__file__).resolve().parents[2]
# La clé GEMINI_API_KEY vient de l'environnement ou d'un .env ignoré par git (règle 10).
load_dotenv(RACINE / ".env")

DOSSIER_DOCKER = RACINE / "docker"
DOSSIER_TRACES = RACINE / "traces"
DOSSIER_RESULTATS = RACINE / "results"
DOSSIER_CACHE = RACINE / ".cache"
FICHIER_SPLIT = RACINE / "eval" / "split.json"

# --- Bac à sable (règle 2) ---------------------------------------------------
SANDBOX_IMAGE = "testgen-sandbox:latest"
SANDBOX_MEMOIRE = "512m"
SANDBOX_CPUS = 1
SANDBOX_PIDS_MAX = 128
SANDBOX_TMPFS_TAILLE = "64m"
SANDBOX_UTILISATEUR = "1000:1000"
SANDBOX_TIMEOUT_S = 30        # durée maximale d'un conteneur
PYTEST_TIMEOUT_S = 5          # durée maximale d'un test (pytest-timeout)
MUTANT_TIMEOUT_S = 10         # durée maximale de pytest sur un mutant (sinon : mutant tué)

# --- Modèles LLM (vérifiés à l'étape 4 avec client.models.list()) -----------
MODELE_GENERATEUR = "gemini-3.5-flash-lite"
MODELE_SUPERVISEUR = "gemini-3.5-flash"
MODELE_CRITIQUE = "gemini-3.5-flash"
MODELE_SECOURS_OLLAMA = "qwen2.5-coder:3b"   # développement sans quota uniquement

# --- Acceptation d'un test (règle 5) -----------------------------------------
NB_EXECUTIONS_VALIDATION = 3
SCORE_GRILLE_MIN = 5          # sur 6

# --- Arrêt (règle 6) ---------------------------------------------------------
OBJECTIF_BRANCHES = 0.90
OBJECTIF_MUTANTS = 0.95   # relevé de 0,85 : les tests d'origine font déjà 90,6 % sur dev
MAX_TOURS = 5
MAX_TOURS_SANS_PROGRES = 2
MAX_APPELS_LLM = 12

# --- Sorties LLM (règle 4) ---------------------------------------------------
MAX_RELANCES_VALIDATION = 2

# --- Données ------------------------------------------------------------------
GRAINE_SPLIT = 42
TAILLE_DEV = 40
TAILLE_TEST = 60
NB_TACHES_HUMANEVAL = 164


def gemini_api_key() -> str | None:
    """Renvoie la clé API sans jamais l'écrire nulle part."""
    return os.environ.get("GEMINI_API_KEY")
