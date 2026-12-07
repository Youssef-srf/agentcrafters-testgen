# CLAUDE.md — AgentCrafters : agent de génération et de validation de tests

Projet noté du module IA agentique (Master IA, FSBM, Pr Chemlal), sujet n°19 du catalogue.
Équipe : Youssef Sarraf et Sifeddine Legnioui. Soutenances à partir de la semaine du 14 décembre 2026.
Le guide complet (notions, architecture, schémas, évaluation) est dans le document « Projet n°19 — AgentCrafters »,
onglet « Guide de réalisation ». Ce fichier en est le résumé opérationnel.

## Objectif

Un système multi-agents qui écrit des tests pytest pour du code Python, les exécute dans Docker,
et ne garde que les tests qui passent sur le code correct, sont jugés pertinents et détectent des mutants.
Évalué sur HumanEvalPack (Python) et sur un petit service FastAPI à nous.

## Façon de travailler

- Développement assisté par Claude Code dans le cadre des règles ci-dessous ; l'équipe valide chaque étape et doit pouvoir tout expliquer à la soutenance.
- Avancer étape par étape (liste plus bas). Une étape est finie quand ses tests passent et que sa commande de démo marche.
- À la fin de chaque étape, écrire un résumé de 5 lignes maximum : ce qui a été fait, comment le vérifier,
  et ce qu'il faut savoir expliquer au jury. Puis attendre la validation avant l'étape suivante.
- Objectif de délai : code terminé en deux jours. Préférer une version simple qui marche à une version complète cassée.
- Langue : commentaires et docstrings en français, noms de variables comme dans le guide.

## Règles d'architecture (non négociables)

1. Le LLM ne produit que du texte. Aucun code généré ne s'exécute hors du conteneur Docker du bac à sable
   (pas de `exec()` dans le processus hôte).
2. Bac à sable : conteneur neuf par exécution, `network_disabled=True`, 512 Mo, 1 CPU, 128 processus max,
   système de fichiers en lecture seule sauf `/work` en tmpfs, utilisateur non root, aucun secret monté,
   30 s par exécution, `pytest-timeout` 5 s par test.
3. Les actions sur le code passent par le serveur MCP `testlab` (SDK `mcp` v2, classe `MCPServer`).
   À partir de l'étape 7, l'orchestrateur ne lance plus aucun conteneur lui-même.
4. Toute sortie de LLM est validée par un modèle pydantic ; en cas de `ValidationError`, renvoyer l'erreur
   exacte au modèle, 2 fois au plus (relance courte : prompt initial + dernière réponse fautive + erreur).
5. La décision d'accepter un test est du code, jamais un avis de LLM :
   passe 3 fois sur 3 sur le code correct, score de grille >= 5/6, et gagne de la couverture de branches
   ou tue un nouveau mutant.
6. Arrêt : objectifs atteints (90 % des branches, 95 % des mutants — relevé de 85 % car les tests d'origine font déjà 90,6 % sur dev, score agrégé sur les 40 tâches : 444/490 mutants ; 92,6 % en moyenne par tâche), 2 tours sans progrès, 5 tours, ou 12 appels LLM par tâche.
7. `buggy_solution` de HumanEvalPack n'est JAMAIS visible des agents ni exposé par le serveur MCP :
   seul le code d'évaluation l'utilise.
8. Aucun réglage de prompt ou de seuil sur le jeu de test : uniquement sur le jeu de développement.
9. Une ligne JSONL de trace par appel LLM ou outil : horodatage, agent, entrée, sortie brute, modèle, jetons.
10. Aucun service payant. La clé `GEMINI_API_KEY` vient d'une variable d'environnement ou d'un `.env`
    listé dans `.gitignore` ; elle n'est jamais écrite dans le code ni dans les traces.

## Stack

- Python 3.11.17 géré par uv (`.venv`). Environnement réel : Windows 11, Docker Desktop, terminal PowerShell.
- `langgraph` 1.2.x, `pydantic` 2, `google-genai` (pas `google-generativeai`, déprécié), `mcp` v2, `docker`,
  `datasets`, `pytest`, `pytest-cov`, `pytest-timeout`, `fastapi`, `httpx`, `pandas`, `matplotlib`,
  `scipy`, `typer`, `rich`.
- `mutmut` n'est finalement pas utilisé (il ne fonctionne pas sous Windows) : tous les scores de mutation
  viennent du moteur `ast` à 6 opérateurs (`src/testgen/mutation.py`).
- Modèles (API Google AI Studio, offre gratuite), en profils dans `config.py` (`TESTGEN_PROFIL`) :
  - profil `gemma` (principal) : `gemma-4-31b-it` pour TOUS les agents (rôles et prompts distincts).
    Limites : 30 req/min, 16 000 jetons d'entrée/min, 14 400 req/jour, partagées entre les 4 agents
    (un seul limiteur par modèle). Option : profil `gemma-26b` (générateur `gemma-4-26b-a4b-it`, quota séparé).
  - **Limite à mentionner dans le rapport** : le 26B prévu pour le générateur renvoyait des 503 en continu
    (2026-12-06), d'où un seul modèle pour tous les agents. Conséquences : le critique juge des tests écrits
    par le même modèle (risque de complaisance, atténué car la décision d'acceptation reste du code, règle 5),
    pas de contraste « petit générateur / gros critique », et un seul quota pour tout le système.
  - profil `flash-lite` (secours) : générateur `gemini-3.5-flash-lite`, autres `gemini-3.1-flash-lite` (15 req/min, 500 req/jour).
  - Un seul profil par campagne, jamais de mélange (le journal de campagne le refuse).
  - `gemini-3.5-flash` n'a pas de quota gratuit ; les autres Flash (20 req/jour) sont inutilisables.
  - Gemma 4 accepte `response_mime_type` JSON + `response_json_schema` (vérifié) ; sinon schéma dans le prompt.
  - Limiteur de débit par modèle (req/min, jetons d'entrée/min, req/jour persistées) dans `debit.py`, à 90 % des limites ;
    erreurs 429/5xx : attente exponentielle 4 s -> 64 s, 14 essais (~13 min ; les 503 arrivent en rafales sur Gemma).
- Cache des réponses LLM par empreinte du prompt (SQLite) : une relance ne doit rien coûter.
- Secours pour développer sans quota : Ollama `qwen2.5-coder:3b`. Jamais pour les résultats finaux.

## Agents

| Agent | Modèle | Sortie |
| --- | --- | --- |
| Superviseur | Gemma 4 31B | `Plan` : étapes parmi un registre fermé (`analyste`, `generateur`, `executeur`, `critique`) |
| Analyste-Couverture | outil + Gemma 4 31B | liste de `TestIntent` à partir des lignes/branches manquantes et mutants survivants |
| Générateur-Tests | Gemma 4 31B | `GeneratedTest` : une fonction pytest par intention |
| Exécuteur-Validation | aucun | `ExecReport` : statut x3, traces, couverture, mutants tués |
| Critique-Pertinence | Gemma 4 31B | `Rubric` (6 booléens) pour un test qui passe, `Repair` pour un test qui échoue ; un test à la fois |

Grille : `affirme_un_comportement`, `oracle_issu_de_la_spec`, `deterministe`, `un_seul_comportement`,
`nom_descriptif`, `pas_de_doublon`. La somme est faite par le code.

Topologies à comparer, même budget : superviseur (étoile, tous les agents reviennent au superviseur, le LLM
du superviseur n'est appelé qu'une fois par tour) et chaîne linéaire (arêtes fixes). `recursion_limit` = garde-fou.

## Structure du dépôt

```
agentcrafters-testgen/
├── CLAUDE.md
├── pyproject.toml
├── README.md
├── docker/sandbox.Dockerfile, docker/runner/run.py
├── src/testgen/  config, llm, schemas, state, prompts/, agents/, filtre, graph,
│                 mcp_server/server.py, mcp_client, sandbox, mutation, tasks, tracing, cli
├── targets/library_api/   service FastAPI + bugs/bug_01.patch à bug_05.patch
├── eval/  split.py, run_campaign.py, metrics.py, figures.py
├── tests/   tests du système lui-même
├── results/  CSV
└── traces/   JSONL
```

## Étapes (dans l'ordre)

1. Socle : pyproject, config, image du bac à sable, `run_in_sandbox`.
   Fini quand : un test écrit à la main sur HumanEval/0 renvoie sa couverture ; un test vérifie que le réseau est coupé.
2. Données : chargement de `bigcode/humanevalpack` (Python), `split.py` (graine 42 : 40 dev, 60 test).
   Fini quand : les tests d'origine passent sur `canonical_solution` et échouent sur `buggy_solution` pour toutes les tâches dev.
3. Mutation : 6 opérateurs `ast` (comparaison, arithmétique, booléen, constante, condition, retour), score, diffs.
   Fini quand : score de mutation des tests d'origine calculé sur les 40 tâches dev.
4. LLM et traces : `llm.py` (JSON + pydantic + 2 relances + cache + jetons + backoff 429), `tracing.py`.
5. Configurations A (un appel), B (génération + exécution), C (réflexion avec retour externe).
   Fini quand : tableau A/B/C sur les 40 tâches dev, et 20 traces relues.
6. Agents, filtre, graphe superviseur : configurations D (+ critique) et E (+ mutants survivants), plus la chaîne linéaire.
7. Serveur MCP `testlab` (tools `get_coverage_gaps`, `run_tests`, `run_mutants` ; resources `source://`, `spec://` ;
   prompts `generer_tests`, `critiquer_test`) et client. Fini quand : tout passe par `tools/call`.
8. Cible d'intégration : service FastAPI (6 à 8 routes, SQLite), 5 bugs injectés, mode intégration du générateur.
9. Évaluation : `run_campaign.py`, métriques (tests valides, couverture lignes/branches, score de mutation (moteur ast à 6 opérateurs),
   détection du bug réel, coût, rejet du critique), Wilcoxon apparié, figures. Référence : tests d'origine.
   Plan retenu (2026-12-06, à cause des 503) : 30 tâches `test30` tirées parmi les 60 de test (graine 42,
   figées dans `eval/split.json`), A à E et E-chaîne, en 3 PASSES (passe = toutes les configurations sur
   les 30 tâches ; la passe 2 commence quand la passe 1 est finie). L'analyse n'utilise que les passes complètes
   et les tâches terminées par toutes les configurations (exclusions affichées).
10. README (architecture, commande de reproduction, résultats) et démo de soutenance.
    Retenu (2026-12-07) : `scripts\demo.ps1` -> `eval/demo.py`, qui REJOUE deux unités des campagnes finales
    depuis le cache seul (`TESTGEN_CACHE_SEUL=1` : réponse absente -> `ReponseAbsenteDuCache`, arrêt, aucun
    appel à l'API, aucune clé) : E | HumanEval_29 | passe 2 (filtre : 3 tests à 6/6, 1 accepté) et
    C | library_api | passe 1 (réparation de « déjá », 5 bugs détectés). Agents, MCP et Docker réellement
    exécutés ; HumanEvalPack lu hors ligne (HF_HUB_OFFLINE, transmis aussi au serveur MCP par
    `mcp_client.VARIABLES_TRANSMISES`, sans aucun secret). Traces : traces/demo/.

## Choix de conception des étapes 5 et 6

- A, B et le 1er tour de C envoient le même prompt (même répétition) : réponse partagée par le cache, comparaison appariée.
- Couverture et mutation sont toujours mesurées sur les seuls tests valides (3/3) ; A livre aussi ses tests faux,
  donc « bug détecté » exige une suite verte sur le code correct.
- D et E ne diffèrent que par les mutants survivants donnés à l'Analyste (ablation propre).
- Critique : appelé seulement sur les tests valides qui apporteraient une branche ou un mutant (le code pré-filtre),
  4 jugements + 2 réparations max par tour, pour tenir dans 12 appels.
- Exécuteur : apport PROPRE de chaque test (couverture du test seul, mode `par_test` du runner ; mutants qu'il tue).
- E et E-chaîne partagent VOLONTAIREMENT le cache (même prompt, même répétition -> même réponse) : tirages
  communs, comparaison appariée qui isole l'effet de la topologie. Leurs résultats ne diffèrent que si le
  superviseur choisit un autre chemin que la chaîne ; l'analyse (`eval/metrics.py`, `divergences`) compte ces
  unités et ne mesure l'écart E-chaîne - E que sur elles (`results/<campagne>_divergences.csv`, `topologies.tex`).
- Mesure finale de D/E identique à A/B/C : la suite acceptée est réexécutée et mutée en entier.
- Étape 7 : l'orchestrateur n'appelle plus le bac à sable ; `mcp_client.py` lance le serveur `testlab` en
  sous-processus stdio et passe par `tools/call` (`get_coverage_gaps`, `run_tests`, `run_mutants`). Le serveur
  prend un `task_id` (jamais de code), lit la tâche via `tasks.py` et n'expose que `source://` et `spec://`.
  Les prompts MCP `generer_tests` / `critiquer_test` rendent les mêmes gabarits que ceux des agents.
  Preuve testée : avec `_executer_conteneur` interdit dans le processus orchestrateur, la configuration B fonctionne.
- Étape 8 : cible `targets/library_api/` (service « bibliothèque », 8 routes, SQLite en mémoire, une base neuve
  par `creer_app()`), spécification `SPEC.md`, 5 bugs d'une ligne en patchs `bugs/bug_0N.patch`, suite de
  référence `tests_reference.py` (équivalent des tests d'origine). `tasks.py` ne lit que le code et SPEC.md
  (tâche `library_api`, `mode="integration"`, partie `cible`) ; bugs et référence : seulement `eval/cible.py`.
  Mode intégration : gabarits `<nom>_integration.md` (système, initial, réflexion, intentions, analyste) qui
  remplacent les gabarits HumanEval, inchangés ; les tests passent par `TestClient(creer_app())`, importé
  dans l'en-tête seulement s'il sert. « Bug détecté » sur la cible = part des 5 bugs que la suite verte fait échouer.
- Sorties refusées (dev A/B/C) : 22 des 92 appels réels, dont 15 à cause d'une clôture ``` isolée après le JSON.
  Depuis l'étape 9, `extraire_json` retire aussi une clôture isolée (même code pour toutes les configurations
  de la campagne finale) ; le tableau dev A/B/C a été mesuré avant cette correction.
- Incidents de l'API : chaque ligne du journal porte `incidents_api` (codes 429/5xx, attente, temps perdu),
  recalculé depuis les traces par `eval/incidents.py` (vaut aussi pour les campagnes plus anciennes).

## Commandes

Environnement réel : Windows + Docker Desktop, terminal PowerShell, Python 3.11.17 géré par uv.

```powershell
uv sync                         # installation (crée .venv avec Python 3.11.17)
uv run testgen build-sandbox    # construit l'image testgen-sandbox:<empreinte de docker/>
uv run pytest                   # tests du système
uv run testgen check-sandbox    # démo étape 1 : HumanEval/0, statut x3 + couverture
uv run python -m eval.split     # (re)génère eval/split.json (graine 42, déjà versionné)
uv run python -m eval.verifier_taches --partie dev   # démo étape 2 -> results/verification_dev.csv
uv run testgen mutants HumanEval_0 --diffs            # liste des mutants d'une tâche
uv run python -m eval.mutation_origine --partie dev  # démo étape 3 -> results/mutation_origine_dev.csv
uv run testgen llm-ping --agent critique   # démo étape 4 : appel réel puis cache, trace dans traces/
uv run python -m eval.estimation           # estimation appels / durée des campagnes
uv run python -m eval.run_campaign --configs A,B,C --partie dev   # démo étape 5 (reprise : relancer la même commande)
uv run python -m eval.relire_traces --campagne dev_ABC_gemma --n 20  # relecture de 20 appels LLM
uv run python -m eval.relire_traces --campagne dev_ABC_gemma --n 20 --classer  # + échecs classés (Docker, sans LLM)
uv run python -m eval.run_campaign --configs D,E,E-chaine --partie dev   # étape 6 (D, E superviseur, E en chaîne)
uv run testgen mcp-demo         # démo étape 7 : serveur testlab en stdio, tools/call
uv run python -m testgen.mcp_server.server   # serveur MCP seul (stdio), pour un client externe
uv run python -m eval.verifier_cible            # démo étape 8 : référence verte, 5 bugs détectés, mutation
uv run python -m eval.run_campaign --configs B,E --partie cible   # campagne sur le service FastAPI
uv run python -m eval.incidents --campagne dev_ABC_gemma   # erreurs 429/5xx et temps perdu (rapport)
uv run python -m eval.verifier_taches --partie test ; uv run python -m eval.mutation_origine --partie test  # références test
uv run python -m eval.split --test30            # (déjà fait, versionné) 30 tâches test tirées avec la graine 42
uv run python -m eval.estimation                # durée d'une passe (débit mesuré, 503 compris)
Start-Process powershell -ArgumentList '-NoProfile','-ExecutionPolicy','Bypass','-File','scripts\campagne_finale.ps1' -WindowStyle Minimized   # étape 9, processus indépendant
Get-Content results\campagnes\test_final_gemma.log -Wait -Tail 20   # suivi de la campagne finale
Start-Process powershell -ArgumentList '-NoProfile','-ExecutionPolicy','Bypass','-File','scripts\campagne_cible.ps1' -WindowStyle Minimized   # cible FastAPI, APRÈS test30
uv run python -m eval.metrics --campagne cible_final_gemma --partie cible --descriptif   # 1 tâche : moyenne des passes terminées, 5 bugs, sans test
uv run python -m eval.figures --campagne cible_final_gemma --partie cible --descriptif   # results/tables/cible.tex
uv run python -m eval.journal --campagne dev_ABC_gemma --tache HumanEval_28 --configs A,B,C --raison "504 persistants"  # marquer non aboutie
uv run python -m eval.metrics --campagne test_final_gemma --partie test30   # synthèse, IC 95 %, Wilcoxon apparié + Holm
uv run python -m eval.figures --campagne test_final_gemma --partie test30   # results/figures/*.pdf, results/tables/*.tex
uv run python -m eval.run_campaign --configs D,E --partie dev --taches HumanEval_71,HumanEval_139   # essai rapide (--taches)
uv run pytest -m "not reseau"   # tests sans appel réel à l'API
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\demo.ps1   # démo de soutenance (cache seul, sans clé ; -Partie e|c)
```

Identifiants vérifiés le 2026-12-06 avec `client.models.list()` (voir Stack). Profil : `$env:TESTGEN_PROFIL = "flash-lite"`.
Reprise : une campagne écrit chaque unité (config, tâche, répétition) terminée dans un journal JSONL (`eval/journal.py`) ;
relancer la même commande saute les unités faites. Quota du jour épuisé -> arrêt propre, relancer après minuit (Pacifique).
Estimation (profil gemma, tout sur le 31B, `eval.estimation`) : une passe de la campagne finale ≈ 1 135 appels,
1 M jetons d'entrée ; 1,2 h sans 503, mais ≈ 13 h avec 8 fils au débit observé sur dev (10,6 appels réussis par fil
et par heure, 6,7 essais par appel réussi) ; ≈ 7 600 essais, sous le plafond de 12 960 essais/jour du limiteur. Cache : `.cache/llm_cache.sqlite` (empreinte incluant `repetition`).
Secours sans quota : `$env:TESTGEN_FOURNISSEUR = "ollama"` (jamais pour les résultats finaux) ;
modèle : `$env:TESTGEN_MODELE_OLLAMA` (défaut `qwen2.5-coder:3b` ; installé ici : `qwen2.5-coder:7b`). Toujours avec `--nom essai_...`.
Étape 9 : passes complètes l'une après l'autre (`--passes 3`) ; dans une passe, une unité en erreur est réessayée
une fois, puis marquée « non aboutie » dans le journal (la passe peut finir ; `--reessayer-non-abouties` pour les
refaire). `--attendre-quota` : quota du jour atteint -> attente de minuit (Pacifique) puis reprise.
Dev A/B/C : HumanEval_28 (A, B, C) et HumanEval_56 (C) non abouties (503/504 persistants) -> 38 tâches retenues.
Statistiques : unité = tâche (passes moyennées), Wilcoxon signé apparié sur les tâches communes, Holm par métrique,
IC 95 % bootstrap (graine 42). Références test : 60/60 tests d'origine verts et détectent le bug ; mutation 93,2 % agrégé (643/690), 95,3 % en moyenne par tâche.

L'image est étiquetée par l'empreinte de `docker/` (`testgen-sandbox:<empreinte>`) : si `run.py` ou le
Dockerfile change, `sandbox.py` refuse de tourner tant que `uv run testgen build-sandbox` n'a pas été relancé
(les tests la reconstruisent seuls). Reconstruire ne remplace jamais l'image d'une campagne en cours.
(La campagne dev A/B/C lancée avant l'étape 8 tourne sur l'ancienne `testgen-sandbox:latest`, sans FastAPI.)

Cloisonnement (règle 7) : `src/testgen/tasks.py` ne charge que `task_id, prompt, canonical_solution, entry_point`.
La solution buggée et les tests d'origine ne sont lus que par `eval/verite_terrain.py`, jamais importé par `src/testgen`.

Note : le payload est transmis au conteneur par la variable d'environnement `TESTGEN_PAYLOAD`
(zlib + base64, 120 Ko max) et non par montage : Docker Desktop refuse les montages lancés depuis PowerShell.
