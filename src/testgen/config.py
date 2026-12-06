"""Configuration centrale : chemins, limites du bac à sable, modèles, seuils.

Tous les seuils sont fixés ici une fois pour toutes. Règle 8 : on ne les règle
que sur le jeu de développement, jamais sur le jeu de test.
"""

import os
from typing import NamedTuple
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
SANDBOX_IMAGE = "testgen-sandbox"   # étiquette = empreinte de docker/ (voir sandbox.image_sandbox)
SANDBOX_MEMOIRE = "512m"
SANDBOX_CPUS = 1
SANDBOX_PIDS_MAX = 128
SANDBOX_TMPFS_TAILLE = "64m"
SANDBOX_UTILISATEUR = "1000:1000"
SANDBOX_TIMEOUT_S = 30        # durée maximale d'un conteneur
PYTEST_TIMEOUT_S = 5          # durée maximale d'un test (pytest-timeout)
MUTANT_TIMEOUT_S = 10         # durée maximale de pytest sur un mutant (sinon : mutant tué)

# --- Modèles LLM (identifiants vérifiés le 2026-12-06 avec client.models.list()) --
# Un PROFIL fixe le modèle de chaque agent. Une campagne n'utilise qu'un seul
# profil, jamais de mélange (le journal de campagne le vérifie).
# Profil choisi par la variable d'environnement TESTGEN_PROFIL (défaut : gemma).
PROFILS: dict[str, dict[str, str]] = {
    # Profil principal : un seul modèle (Gemma 4 31B) pour tous les agents ; les rôles
    # diffèrent par leurs prompts. Choix du 2026-12-06 : le 26B renvoyait des 503 en
    # continu. Limite à mentionner dans le rapport : générateur et critique partagent
    # le même modèle (biais d'auto-évaluation possible) et le même quota.
    "gemma": {
        "generateur": "gemma-4-31b-it",
        "superviseur": "gemma-4-31b-it",
        "analyste": "gemma-4-31b-it",
        "critique": "gemma-4-31b-it",
    },
    # Option pour plus tard : générateur sur le 26B (quota distinct du 31B).
    "gemma-26b": {
        "generateur": "gemma-4-26b-a4b-it",
        "superviseur": "gemma-4-31b-it",
        "analyste": "gemma-4-31b-it",
        "critique": "gemma-4-31b-it",
    },
    "flash-lite": {                              # secours (500 requêtes/jour par modèle)
        "generateur": "gemini-3.5-flash-lite",
        "superviseur": "gemini-3.1-flash-lite",
        "analyste": "gemini-3.1-flash-lite",
        "critique": "gemini-3.1-flash-lite",
    },
}
PROFIL_DEFAUT = "gemma"
# Développement sans quota uniquement (jamais pour les résultats) ; TESTGEN_MODELE_OLLAMA pour en changer.
MODELE_SECOURS_OLLAMA = os.environ.get("TESTGEN_MODELE_OLLAMA", "qwen2.5-coder:3b")


class Limite(NamedTuple):
    """Quota gratuit AI Studio d'un modèle."""
    requetes_min: int
    jetons_entree_min: int
    requetes_jour: int
    schema_natif: bool   # accepte response_mime_type JSON + response_json_schema


# Limites réelles du compte (AI Studio, offre gratuite), relevées le 2026-12-06.
LIMITES: dict[str, Limite] = {
    "gemma-4-26b-a4b-it": Limite(30, 16_000, 14_400, schema_natif=True),
    "gemma-4-31b-it": Limite(30, 16_000, 14_400, schema_natif=True),
    # Jetons/min des Flash-Lite non communiqués : valeur standard de l'offre gratuite.
    "gemini-3.5-flash-lite": Limite(15, 250_000, 500, schema_natif=True),
    "gemini-3.1-flash-lite": Limite(15, 250_000, 500, schema_natif=True),
}
MARGE_DEBIT = 0.9   # on vise 90 % des limites pour ne pas frôler les 429


def profil_actif() -> str:
    profil = os.environ.get("TESTGEN_PROFIL", PROFIL_DEFAUT)
    if profil not in PROFILS:
        raise ValueError(f"profil inconnu : {profil} (choix : {', '.join(PROFILS)})")
    return profil


def modele_pour(agent: str) -> str:
    """Modèle de l'agent dans le profil actif (les agents hors registre prennent le générateur)."""
    modeles = PROFILS[profil_actif()]
    return modeles.get(agent, modeles["generateur"])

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
TAILLE_TEST_FINAL = 30   # campagne finale : 30 tâches tirées parmi les 60 de test (graine 42), partie « test30 »
NB_TACHES_HUMANEVAL = 164


def gemini_api_key() -> str | None:
    """Renvoie la clé API sans jamais l'écrire nulle part."""
    return os.environ.get("GEMINI_API_KEY")
