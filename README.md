# AgentCrafters — testgen

Système multi-agents (LangGraph + Gemma 4 31B) qui écrit des tests pytest pour du code Python.
Les tests sont exécutés dans un conteneur Docker isolé (sans réseau). Le système ne garde que ceux qui
passent 3 fois sur 3 sur le code correct, sont jugés pertinents par une grille et apportent de la
couverture de branches ou tuent un mutant. Les actions sur le code passent par un serveur MCP (`testlab`).
Évaluation sur HumanEvalPack (Python) et sur un petit service FastAPI (`targets/library_api`, 5 bugs injectés),
avec une ablation des configurations A à E et une comparaison des topologies superviseur / chaîne.

Projet du module IA agentique (Master IA, FSBM). Détails de conception : `CLAUDE.md`.

## Architecture

```mermaid
flowchart TB
    LLM["LLM Gemini API (Google AI Studio)<br/>gemma-4-31b-it pour tous les agents"]

    subgraph ORCH["Orchestrateur LangGraph (processus hôte, aucun code généré exécuté)"]
        SUP["Superviseur<br/>Plan"]
        ANA["Analyste-Couverture<br/>TestIntent"]
        GEN["Générateur-Tests<br/>GeneratedTest"]
        CRI["Critique-Pertinence<br/>Rubric / Repair"]
        EXE["Exécuteur-Validation<br/>(sans LLM)"]
        FIL["Filtre (code)<br/>3/3, grille ≥ 5/6,<br/>gain de branche ou de mutant"]
        CLI["Client MCP"]
        SUP <--> ANA
        SUP <--> GEN
        SUP <--> EXE
        SUP <--> CRI
        CRI --> FIL
        ANA --> CLI
        EXE --> CLI
    end

    SUP -. "prompt / JSON validé par pydantic" .-> LLM
    ANA -.-> LLM
    GEN -.-> LLM
    CRI -.-> LLM

    SRV["Serveur MCP testlab (stdio)<br/>tools : get_coverage_gaps, run_tests, run_mutants<br/>resources : source://, spec://"]
    BOX["Bac à sable Docker<br/>conteneur neuf, sans réseau, 512 Mo, 1 CPU,<br/>non root, lecture seule sauf /work, 30 s"]
    CLI -- "tools/call (task_id, tests)" --> SRV
    SRV --> BOX

    subgraph EVAL["Banc d'évaluation séparé (eval/)"]
        CAMP["run_campaign<br/>configs A à E, E-chaîne, passes"]
        VT["Vérité terrain (verite_terrain, cible)<br/>solution buggée, tests d'origine, bugs injectés<br/>jamais vue par les agents"]
        MET["Métriques (metrics, figures)<br/>Wilcoxon apparié + Holm, figures"]
    end

    CAMP --> ORCH
    VT -- "mesure finale" --> BOX
    CAMP --> MET
```

Chaque agent LLM ne produit que du texte JSON, validé par un modèle pydantic (2 relances au plus avec
l'erreur exacte), avec cache SQLite, limiteur de débit et une trace JSONL par appel. Toute exécution de code
passe par le serveur MCP `testlab`, qui ne reçoit qu'un identifiant de tâche et des tests, et lance un
conteneur Docker neuf et isolé à chaque fois. La décision d'accepter un test est prise par le filtre, du code
pur, jamais par le LLM. Le banc d'évaluation est le seul à lire la solution buggée et les tests d'origine :
les agents et le serveur MCP n'y ont jamais accès.

## Résultats

**HumanEvalPack, test30** : 27 tâches retenues sur 30 (HumanEval_106, _126 et _146 exclues pour toutes les
configurations, D n'y ayant pas abouti à cause des 503), 3 passes, moyenne par tâche (passes moyennées).
R = tests d'origine de HumanEvalPack. Source : `results/synthese_finale.md`.

| Config | Bug réel détecté | Mutation [IC 95 %] | Branches | Appels LLM |
|---|---|---|---|---|
| R (tests d'origine) | 100,0 % | 94,1 % [90,3 – 97,6] | 97,7 % | – |
| A (un appel) | 75,3 % | 95,8 % [92,7 – 98,4] | 98,5 % | 1,3 |
| B (+ exécution) | 98,8 % | 95,8 % [92,7 – 98,4] | 98,5 % | 1,3 |
| C (+ réflexion) | 100,0 % | 97,4 % [94,6 – 99,5] | 100,0 % | 1,8 |
| D (+ critique) | 95,1 % | 94,4 % [89,8 – 98,0] | 97,6 % | 9,0 |
| E (+ mutants survivants) | 88,9 % | 94,1 % [89,4 – 97,8] | 97,9 % | 9,4 |
| E-chaîne | 88,9 % | 94,7 % [90,4 – 98,2] | 98,2 % | 8,3 |

Après correction de Holm, seules les différences de coût sont significatives.

**Cible FastAPI `library_api`** (1 tâche, 3 passes ; D : 2 passes), part des 5 bugs injectés que la suite
verte fait échouer, en moyenne sur les passes ; descriptif seulement, sans test statistique :

| Config | Passes | Bugs détectés | Appels LLM |
|---|---|---|---|
| R (`tests_reference.py`) | – | 5/5 | – |
| A | 3 | 33,3 % | 1,0 |
| B | 3 | 80,0 % | 1,0 |
| C | 3 | 100,0 % | 5,7 |
| D | 2 | 40,0 % | 12,0 |
| E | 3 | 40,0 % | 12,0 |
| E-chaîne | 3 | 53,3 % | 12,0 |

## Pourquoi D et E ne font pas mieux

- **Le filtre jette des tests utiles quand le vrai bug n'est pas un mutant.** Il ne garde que les tests qui
  apportent une nouvelle branche ou tuent un nouveau mutant : 2,3 tests par suite pour D et E, contre 8,2
  pour C. Sur test30, 22 unités D/E/E-chaîne (sur 243) ratent le bug réel. Pour 10 d'entre elles
  (HumanEval_44 et HumanEval_9, toutes en E ou E-chaîne), un test refusé comme « redondant » aurait
  détecté le bug (par exemple `rolling_max([1, 2, 3]) == [1, 2, 3]` contre `max(numbers)`).
- **Pour les autres ratés, c'est la génération, pas le filtre.** Pour HumanEval_51 et HumanEval_82, aucun
  test généré ne détecte le bug (le bug de HumanEval_51 ajoute « w » et « y » aux voyelles, et aucun test
  n'utilise ces lettres). De même sur la cible, aucun test de D/E ne détecte bug_03 ni bug_04 : l'Analyste
  part des branches manquantes et des mutants survivants, alors que ces bugs sont dans du code déjà couvert
  et ne correspondent à aucun mutant.
- **Le budget de 12 appels part ailleurs que dans la génération.** Sur la cible, D et E l'épuisent à chaque
  unité. La moitié va au critique (un appel par test jugé), qui ne rejette presque rien (0,3 à 1 % sur
  test30). Il ne reste que 2 appels de génération, contre 5,7 pour C.

## Limites

- Un seul modèle (Gemma 4 31B) pour tous les agents : le critique juge des tests écrits par le même modèle
  (le 26B prévu pour le générateur renvoyait des 503 en continu).
- Échantillon réduit : 27 tâches HumanEvalPack et une seule application FastAPI, donc peu de puissance
  statistique.
- Moteur de mutation maison (6 opérateurs `ast`) ; les mutants équivalents ne sont pas retirés, ce qui
  plafonne les scores sous 100 %.
- Le critère de sélection est guidé par nos propres mutants : il écarte des tests utiles quand le vrai bug
  n'en fait pas partie.
- API gratuite saturée : 4 961 erreurs 503 sur test30, 74 % du temps d'attente du LLM perdu en erreurs et réessais, d'où
  3 tâches exclues et 2 passes seulement pour D sur la cible.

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

Le premier lancement télécharge HumanEvalPack (`bigcode/humanevalpack`) depuis Hugging Face : Internet est
nécessaire une fois, ensuite le jeu de données est lu dans le cache local de Hugging Face.

## Démo

Rejoue deux unités des campagnes finales **uniquement depuis le cache** des réponses du LLM
(`.cache/llm_cache.sqlite`) : aucune clé, aucun appel à l'API. Agents, serveur MCP et tests dans Docker
sont réellement exécutés. Prérequis : Docker Desktop lancé, image construite (`uv run testgen build-sandbox`),
HumanEvalPack déjà téléchargé (la démo le lit hors ligne).

Ce cache local `.cache/llm_cache.sqlite` est produit par les campagnes et **n'est pas versionné** (`.gitignore`) :
sur un clone neuf, il faut d'abord relancer les campagnes concernées (ou recopier le fichier) pour que la
démo trouve les réponses.

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\demo.ps1            # les deux parties
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\demo.ps1 -Partie e  # partie 1 seule
```

1. **E sur HumanEval_29** (passe 2) : plan du superviseur, intentions de l'analyste, 3 tests générés,
   pytest x3 dans Docker, grille du critique (6/6 pour les trois), puis le filtre (du code) qui n'en garde
   qu'un : les deux autres ne tuent aucun mutant de plus. Environ 15 s.
2. **C sur la cible FastAPI** `library_api` (passe 1) : 2 tests faux (« déjá » au lieu de « déjà »),
   l'erreur de pytest renvoyée au générateur, la correction au tour suivant, puis les 5 bugs injectés
   détectés. Environ 15 min (135 mutants mutés à chaque tour, 5 tours) : à lancer avant de passer devant le jury.

Si une réponse manque dans le cache (prompt modifié, autre cache), la démo s'arrête avec un message clair
sans appeler l'API. Traces de la démo : `traces/demo/`.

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
