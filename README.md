# AgentCrafters — testgen

Système multi-agents (LangGraph + Gemma 4 31B) qui écrit des tests pytest pour du code Python.
Les tests sont exécutés dans un conteneur Docker isolé (sans réseau). Le système ne garde que ceux qui
passent 3 fois sur 3 sur le code correct, sont jugés pertinents par une grille et apportent de la
couverture de branches ou tuent un mutant. Les actions sur le code passent par un serveur MCP (`testlab`).
Évaluation sur HumanEvalPack (Python) et sur un petit service FastAPI (`targets/library_api`, 5 bugs injectés),
avec une ablation des configurations A à E et une comparaison des topologies superviseur / chaîne.

Projet du module IA agentique (Master IA, FSBM). Détails de conception : `CLAUDE.md`.
La documentation complète (architecture, résultats) viendra à l'étape 10.

## Installation

Prérequis : [uv](https://docs.astral.sh/uv/), Docker (Docker Desktop sous Windows), une clé gratuite
Google AI Studio.

```powershell
uv sync                          # Python 3.11 et dépendances dans .venv
uv run testgen build-sandbox     # image Docker du bac à sable
```

Créer un fichier `.env` à la racine (il est ignoré par git, ne jamais le commiter) :

```
GEMINI_API_KEY=votre_clé
```

Vérification :

```powershell
uv run testgen check-sandbox     # un test sur HumanEval/0 dans le conteneur : statut x3 + couverture
uv run pytest -m "not reseau"    # tests du système, sans appel à l'API
```

## Lancer une tâche

```powershell
uv run python -m eval.run_campaign --configs E --partie dev --taches HumanEval_0 --nom essai_E
```

Configurations : `A` (un appel), `B` (+ exécution), `C` (+ réflexion), `D` (+ critique),
`E` (+ mutants survivants, superviseur), `E-chaine` (E en chaîne linéaire).
Traces JSONL dans `traces/<nom>/`, résultats dans `results/`.

## Lancer une campagne

```powershell
uv run python -m eval.run_campaign --configs A,B,C,D,E,E-chaine --partie test30 --passes 3 --workers 8 --nom test_final_gemma --attendre-quota
uv run python -m eval.metrics --campagne test_final_gemma --partie test30   # synthèse, Wilcoxon apparié + Holm
uv run python -m eval.figures --campagne test_final_gemma --partie test30   # figures PDF et tableaux LaTeX
```

Une campagne reprend là où elle s'est arrêtée : il suffit de relancer la même commande.
Sous Windows, `scripts\campagne_finale.ps1` la lance dans un processus indépendant.
