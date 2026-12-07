# Synthèse finale — campagnes `test_final_gemma` (test30) et `cible_final_gemma` (library_api)

Profil `gemma` (Gemma 4 31B pour tous les agents), 3 passes par configuration. Sources :
`results/test_final_gemma_synthese.csv`, `results/test_final_gemma_wilcoxon.csv`,
`results/test_final_gemma_divergences.csv`, journaux `results/campagnes/*.jsonl`, traces `traces/<campagne>/`.
R = tests d'origine de HumanEvalPack (pour la cible : `tests_reference.py`).

## 1. État des campagnes

| Campagne | Fin | Unités terminées | Non abouties (config, tâche, passe) | Passes complètes |
|---|---|---|---|---|
| test_final_gemma | FIN 2026-12-07T06:01:30, code 0 | 537 / 540 | D, HumanEval_126, passe 2 ; D, HumanEval_106, passe 3 ; D, HumanEval_146, passe 3 (503 persistants) | 3 |
| cible_final_gemma | FIN 2026-12-07T00:26:23, code 0 | 17 / 18 | D, library_api, passe 2 (503 persistants) | 3 |

Périmètre test30 : 3 passes, **27 tâches retenues sur 30** (HumanEval_106, _126 et _146 exclues, pour
toutes les configurations, car D n'y a pas abouti), soit 486 unités.

## 2. test30 : résultats par configuration (moyenne par tâche, passes moyennées, 27 tâches)

| Config | Tests valides (3/3) | Acceptés par le filtre | Suite verte | Lignes | Branches | Mutation [IC 95 %] | Bug réel détecté | Taille de la suite finale | Appels | Jetons entrée | Jetons sortie | Temps (s) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| R | 100,0 % | – | 100,0 % | 99,2 % | 97,7 % | 94,1 % [90,3 – 97,6] | 100,0 % | – | – | – | – | – |
| A | 95,9 % | – | 76,5 % | 99,6 % | 98,5 % | 95,8 % [92,7 – 98,4] | 75,3 % | 7,7 | 1,3 | 1 253 | 942 | 195 |
| B | 95,9 % | – | 100,0 % | 99,6 % | 98,5 % | 95,8 % [92,7 – 98,4] | 98,8 % | 7,4 | 1,3 | 1 253 | 942 | 16 |
| C | 96,2 % | – | 100,0 % | 100,0 % | 100,0 % | 97,4 % [94,6 – 99,5] | 100,0 % | 8,2 | 1,8 | 1 987 | 1 122 | 100 |
| D | 98,7 % | 39,2 % | 100,0 % | 98,9 % | 97,6 % | 94,4 % [89,8 – 98,0] | 95,1 % | 2,3 | 9,0 | 7 378 | 1 699 | 1 011 |
| E | 98,8 % | 36,6 % | 100,0 % | 99,0 % | 97,9 % | 94,1 % [89,4 – 97,8] | 88,9 % | 2,3 | 9,4 | 8 142 | 1 867 | 1 088 |
| E-chaîne | 99,0 % | 36,6 % | 100,0 % | 99,2 % | 98,2 % | 94,7 % [90,4 – 98,2] | 88,9 % | 2,4 | 8,3 | 8 100 | 1 892 | 191 |

**Tests valides** : même définition pour toutes les configurations, la part des tests exécutés qui passent
3 fois sur 3 sur le code correct (pour D et E : événements `executeur` de l'historique, tests réparés compris).
**Acceptés par le filtre** (D et E seulement) : tests générés retenus dans la suite finale (règle 5).
Taille de la suite finale : nombre de tests livrés (A : tous ; B, C : les valides ; D, E : les acceptés).

Le **temps** n'est pas comparable entre configurations : il dépend surtout du cache et des 503. B réutilise
la réponse de A (16 s), E-chaîne celles de E (191 s contre 1 088 s). Il ne figure plus dans `cout.tex`.

## 3. Tests de Wilcoxon signés appariés (27 tâches), p brute / p corrigée par Holm

Holm appliqué par métrique sur les 11 comparaisons (5 pour le coût). En gras : p Holm < 0,05.
Entre parenthèses : tâches où la seconde configuration gagne / perd / égalité.

| Comparaison | Branches | Mutation | Bug détecté | Tests valides (3/3) | Appels LLM | Jetons entrée |
|---|---|---|---|---|---|---|
| A → B | 1 / 1 (0/0/27) | 1 / 1 (0/0/27) | 0,0069 / 0,069 (9/0/18) | 1 / 1 (0/0/27) | 1 / 1 | 1 / 1 |
| B → C | 0,18 / 1 (2/0/25) | 0,043 / 0,388 (5/0/22) | 0,317 / 1 (1/0/26) | 0,068 / 0,475 (4/0/23) | 0,0049 / **0,015** | 0,0051 / **0,015** |
| C → D | 0,068 / 0,747 (0/4/23) | 0,018 / 0,180 (0/7/20) | 0,18 / 1 (0/2/25) | 0,037 / 0,293 (8/2/17) | 5,5e-06 / **2,8e-05** | 1,5e-08 / **7,5e-08** |
| D → E | 0,285 / 1 (2/1/24) | 0,766 / 1 (5/4/18) | 0,276 / 1 (1/2/24) | 0,674 / 1 (3/3/21) | 0,022 / **0,044** | 0,00038 / **0,0015** |
| E → E-chaîne | 0,18 / 1 (2/0/25) | 0,109 / 0,870 (3/0/24) | 1 / 1 (0/0/27) | 0,18 / 0,539 (2/0/25) | 1,2e-05 / **5,0e-05** | 0,239 / 0,477 |
| R → A | 0,593 / 1 (2/1/24) | 0,155 / 1 (8/3/16) | 0,0046 / 0,050 (0/10/17) | 0,0076 / 0,083 (0/9/18) | – | – |
| R → B | 0,593 / 1 (2/1/24) | 0,155 / 1 (8/3/16) | 0,317 / 1 (0/1/26) | 0,0076 / 0,083 (0/9/18) | – | – |
| R → C | 0,102 / 1 (3/0/24) | 0,015 / 0,167 (8/1/18) | 1 / 1 (0/0/27) | 0,0077 / 0,083 (0/9/18) | – | – |
| R → D | 0,715 / 1 (1/3/23) | 0,695 / 1 (6/6/15) | 0,18 / 1 (0/2/25) | 0,068 / 0,475 (0/4/23) | – | – |
| R → E | 1 / 1 (1/2/24) | 0,859 / 1 (6/5/16) | 0,083 / 0,749 (0/3/24) | 0,068 / 0,475 (0/4/23) | – | – |
| R → E-chaîne | 0,655 / 1 (1/1/25) | 0,790 / 1 (6/5/16) | 0,083 / 0,749 (0/3/24) | 0,068 / 0,475 (0/4/23) | – | – |

Seule la colonne « tests valides » a changé par rapport à la version précédente (nouvelle définition) ;
les autres p-values sont identiques.

Lecture : **aucune différence de qualité (branches, mutation, bug, tests valides) n'est significative après Holm.**
Seuls les coûts diffèrent : C coûte plus que B, D beaucoup plus que C, E un peu plus que D, et la chaîne
fait moins d'appels que le superviseur. A → B sur le bug détecté (9 tâches gagnées, 0 perdue) est à la
limite (p Holm = 0,069) : c'est l'effet attendu de l'exécution, qui retire les tests faux.

## 4. Topologies : divergences E / E-chaîne

E et E-chaîne partagent le cache (tirages communs). Le superviseur choisit un autre chemin que la chaîne sur
**20 unités sur 81** (tâche × passe), réparties sur **8 tâches sur 27** : HumanEval_20, _24, _44, _98, _111,
_116, _153, _157. Sur ces 20 unités seulement :

| Métrique | E (superviseur) | E-chaîne | Écart (chaîne − sup.) | + / − | p (Wilcoxon) |
|---|---|---|---|---|---|
| Branches | 96,3 % | 96,3 % | 0,0 pt | 0 / 0 | 1 |
| Mutation | 84,6 % | 85,2 % | +0,6 pt | 1 / 0 | 0,317 |
| Bug détecté | 85,0 % | 85,0 % | 0,0 pt | 0 / 0 | 1 |
| Appels LLM | 12,0 | 10,9 | −1,15 | 0 / 13 | 0,0008 |

Quand le superviseur s'écarte de la chaîne, il atteint le budget de 12 appels sans meilleur résultat.
Arrêts sur l'ensemble : E = 55 objectifs atteints, 26 budget ; E-chaîne = 57 objectifs, 9 budget,
15 sans progrès ; D = 52 objectifs, 14 budget, 15 sans progrès.

## 5. Critique et filtre (test30, 27 tâches × 3 passes)

Rejet du critique (grille < 5/6, parmi les tests jugés) :

| Config | Tests jugés | Rejetés | Taux |
|---|---|---|---|
| D | 326 | 1 | 0,3 % |
| E | 360 | 2 | 0,6 % |
| E-chaîne | 381 | 4 | 1,0 % |

Motifs des décisions du filtre (tous tours confondus) :

| Motif | D | E | E-chaîne |
|---|---|---|---|
| accepté | 183 | 184 | 195 |
| aucune nouvelle branche ni nouveau mutant tué | 142 | 174 | 182 |
| non évalué par le critique (plafond de 4 jugements par tour, ou pas d'apport) | 169 | 131 | 147 |
| échoue sur le code correct | 10 | 6 | 6 |
| grille < 5/6 | 1 | 2 | 4 |
| **total** | 505 | 497 | 534 |

Le critique ne rejette presque rien (même modèle que le générateur, cf. limite de CLAUDE.md) : c'est le
critère de gain (branche ou mutant) qui écarte l'essentiel des tests.

## 5 bis. Le filtre de D/E jette-t-il des tests qui auraient détecté le vrai bug ? (test30)

Méthode (sans appel LLM) : pour chaque unité D, E ou E-chaîne dont la suite finale rate le bug réel, chaque
test refusé par le filtre (dernière version, réparée le cas échéant, relue dans les traces) est exécuté
seul dans le bac à sable sur la solution buggée de HumanEvalPack.

**Taille des suites finales** (moyenne par tâche) : A 7,7 ; B 7,4 ; C 8,2 ; **D 2,3 ; E 2,3 ; E-chaîne 2,4**.
Le filtre ne garde que les tests qui apportent une branche ou un mutant : une fois les objectifs de
couverture et de mutation atteints (souvent dès 1 ou 2 tests), il refuse tous les autres.

**22 unités** (sur 243 unités D/E/E-chaîne) ratent le bug réel, sur 4 tâches : HumanEval_9 (E, E-chaîne :
3 passes chacune), HumanEval_44 (E, E-chaîne : 3 passes), HumanEval_51 (D, E, E-chaîne : 3 passes),
HumanEval_82 (D, passe 1).

| Motif du refus | Tests refusés | dont échouent sur la version buggée |
|---|---|---|
| aucune nouvelle branche ni nouveau mutant tué | 76 | **18** |
| non évalué par le critique | 49 | 7 |
| échoue sur le code correct | 2 | 1 (non utilisable : faux sur le code correct) |

**L'hypothèse est confirmée pour 10 des 22 unités** : au moins un test refusé pour « aucune nouvelle branche
ni nouveau mutant tué » aurait détecté le bug. Ce sont toutes des unités E ou E-chaîne : HumanEval_44
(6 unités sur 6) et HumanEval_9 (4 sur 6). Pour D, 0 sur 4. Pour HumanEval_51 (9 unités) et HumanEval_82,
aucun test généré ne détecte le bug : le bug de HumanEval_51 ajoute « w » et « y » aux voyelles, et aucun
test n'utilise ces lettres ; le défaut est dans la génération, pas dans le filtre.

Exemple (E, HumanEval_9, passe 1 ; bug : `running_max = max(numbers)` au lieu de `max(running_max, n)`) :
la suite acceptée ne contient qu'un test ; celui-ci a été refusé pour « aucune nouvelle branche ni nouveau
mutant tué », car le test déjà accepté couvrait les mêmes branches et tuait les mêmes mutants :
```python
def test_rolling_max_retourne_liste():
    assert rolling_max([1, 2, 3]) == [1, 2, 3]
```
Sur la version buggée : `assert [1, 3, 3] == [1, 2, 3]` → le bug aurait été détecté.
Autre exemple (E-chaîne, HumanEval_44, bug `x -= base` au lieu de `x //= base`) :
`assert change_base(5, 2) == '101'` (refusé, même motif) échoue sur la version buggée (`'111'`).

Conclusion : le critère « gain de branche ou de mutant » mesure l'apport sur la mutation **ast** ; quand le
vrai bug n'est pas parmi les mutants (ici `max(numbers)`, `x -= base`), des tests utiles sont jetés comme
redondants. C'est la principale raison de la baisse du « bug détecté » de C (100 %) à E (88,9 %), même si
elle n'est pas significative après Holm (p = 0,083 brute contre R).

## 6. Cible d'intégration `library_api` (1 tâche, 3 passes ; D : 2 passes)

Mode descriptif d'`eval.metrics` (`--partie cible --descriptif`) : moyenne sur les passes terminées de
chaque configuration (D sur 2 passes, sa passe 2 n'a pas abouti), aucun test statistique (1 tâche).
Tableau LaTeX : `results/tables/cible.tex` ; CSV : `results/cible_final_gemma_synthese.csv`,
`results/cible_final_gemma_bugs.csv`.

| Config | Passes | Tests valides (3/3) | Acceptés par le filtre | Suite verte | Lignes | Branches | Mutation | Bugs détectés | Appels | Jetons entrée |
|---|---|---|---|---|---|---|---|---|---|---|
| R | – | 100,0 % | – | oui | 100,0 % | 100,0 % | 85,9 % | 5/5 | – | – |
| A | 3 | 76,2 % | – | 1/3 | 93,2 % | 78,3 % | 71,1 % | 33,3 % | 1,0 | 4 357 |
| B | 3 | 76,2 % | – | 3/3 | 93,2 % | 78,3 % | 71,1 % | 80,0 % | 1,0 | 4 357 |
| C | 3 | 87,5 % | – | 3/3 | 100,0 % | 100,0 % | 87,4 % | 100,0 % | 5,7 | 30 258 |
| D | 2 | 91,7 % | 75,0 % | 2/2 | 82,4 % | 57,5 % | 56,3 % | 40,0 % | 12,0 | 49 296 |
| E | 3 | 100,0 % | 56,7 % | 3/3 | 88,6 % | 63,3 % | 63,9 % | 40,0 % | 12,0 | 51 602 |
| E-chaîne | 3 | 100,0 % | 76,7 % | 3/3 | 90,7 % | 73,3 % | 68,4 % | 53,3 % | 12,0 | 59 608 |

Bugs détectés, par bug (nombre de passes où la suite verte le fait échouer) :

| Config | bug_01 limite 3 emprunts | bug_02 pénalité | bug_03 emprunts rendus | bug_04 pagination | bug_05 email |
|---|---|---|---|---|---|
| A | 1/3 | 1/3 | 1/3 | 1/3 | 1/3 |
| B | 3/3 | 2/3 | 3/3 | 3/3 | 1/3 |
| C | 3/3 | 3/3 | 3/3 | 3/3 | 3/3 |
| D | 2/2 | 1/2 | 0/2 | 0/2 | 1/2 |
| E | 3/3 | 3/3 | 0/3 | 0/3 | 0/3 |
| E-chaîne | 3/3 | 3/3 | 0/3 | 0/3 | 2/3 |

A : suites rouges en passes 1 et 3 (tests « déjá », voir § 7), d'où 0 bug détecté sur ces passes.
Sur la cible, D et E épuisent le budget de 12 appels à chaque unité (prompts d'intégration plus longs) et
font moins bien que B et C : seul C atteint 5/5 à chaque passe.

### 6 bis. Cible : où passent les 12 appels de D et E, et pourquoi bug_03 et bug_04 échappent

Appels LLM par agent (relus dans les traces ; une sortie refusée par pydantic compte dans le budget) :

| Unité | Superviseur | Analyste | Générateur | Critique (grille) | Critique (réparation) | Total |
|---|---|---|---|---|---|---|
| D passe 1 | 3 | 2 | 1 | 5 | 1 | 12 |
| D passe 3 | 2 | 2 | 3 (dont 1 sortie refusée) | 5 | 0 | 12 |
| E passe 1 | 2 | 2 | 2 | 6 | 0 | 12 |
| E passe 2 | 2 | 2 | 3 (dont 1 sortie refusée) | 5 | 0 | 12 |
| E passe 3 | 2 | 2 | 2 | 6 | 0 | 12 |
| E-chaîne passe 1 | – | 2 | 2 | 8 | 0 | 12 |
| E-chaîne passe 2 | – | 2 | 3 (dont 1 sortie refusée) | 7 | 0 | 12 |
| E-chaîne passe 3 | – | 2 | 2 | 8 | 0 | 12 |

La moitié du budget va au critique (un appel par test jugé), deux appels à l'analyste et deux ou trois au
superviseur : il ne reste que **2 appels de génération** (10 tests au plus, en 2 tours), contre 5,7 appels
de génération pour C (19 tests en moyenne, avec le retour d'exécution).

**Pourquoi bug_03 et bug_04 ne sont jamais détectés.** Chaque test généré par D, E ou E-chaîne (acceptés
et refusés, 75 tests sur les 8 unités) a été exécuté contre les versions bug_03 et bug_04 : **aucun ne les détecte**. Le
filtre n'y est pour rien ; ce sont des tests qui manquent.

- **bug_03** (`disponibles()` compte aussi les emprunts rendus : la requête SQL perd `AND rendu = 0`).
  Il faut emprunter, rendre, puis relire `GET /livres/{id}` (disponibles) ou réemprunter. Les tests de
  retour de D/E (`POST /emprunts/{id}/retour`) ne vérifient que `retard`, `penalite` et `rendu`, pas la
  disponibilité du livre après le retour. Le test de B qui détecte bug_03 (`test_retour_livre_penalite`)
  ajoute justement `assert resp_l.json()["disponibles"] == 1` après le retour.
- **bug_04** (`decalage` pris comme numéro de page : `OFFSET decalage * limite`). Le test de pagination de
  E/E-chaîne (`test_filtrage_pagination_livres_auteur`) appelle `GET /livres?auteur=A1&limite=1&decalage=1` :
  avec `limite=1`, `decalage * limite == decalage`, le bug est invisible. Celui de B utilise
  `limite=2&decalage=1` et attend les ids `[2, 3]`. D n'a aucun test de pagination accepté (celui de la
  passe 3 est « non évalué par le critique » et ne détecte pas non plus le bug).

Cause commune : les intentions de l'Analyste viennent des lignes/branches manquantes et des mutants
survivants. Les deux bugs sont dans du code **déjà couvert** (une chaîne SQL, une expression d'OFFSET) et ne
correspondent à aucun mutant ast : rien ne pousse le système à écrire le test qui les révèle. La grille
« un seul comportement » favorise aussi des tests étroits (une assertion de plus, comme `disponibles == 1`
après un retour, aurait suffi pour bug_03).

## 7. L'erreur « déjá » a-t-elle été réparée ?

Le générateur écrit `déjá` (á) au lieu de `déjà` dans le premier appel des passes 1 et 3
(prompt identique pour A, B et le premier tour de C) : 2 tests faux (doublon de livre, normalisation de l'email).

- **A** livre ces tests : suite rouge en passes 1 et 3.
- **B** les écarte : suite verte, mais le seul test de bug_05 disparaît.
- **C les répare** dans les deux passes. Extrait de `traces/cible_final_gemma/C_library_api_r0.jsonl` :

Appel 0 (générateur, 2026-12-06T18:30:45), sortie brute :
```
assert resp2.status_code == 409\n    assert resp2.json()[\"detail\"] == \"livre déjá enregistré\"
```
Appel 6 (réflexion de C, 18:36:57), entrée — retour d'exécution transmis au modèle :
```
assert resp2.json()["detail"] == "livre déjá enregistré"
Erreur : AssertionError: assert 'livre déjà enregistré' == 'livre déjá enregistré'
  - livre déjá enregistré
  ?          ^
  + livre déjà enregistré
  ?          ^
```
Sortie de l'appel 6 :
```
assert resp2.json()[\"detail\"] == \"livre déjà enregistré\"
```
Les deux tests réparés figurent dans la suite livrée de C (passes 1 et 3), et C détecte bug_05 à chaque passe.
- **D, E, E-chaîne** : l'erreur n'apparaît dans aucune de leurs traces (prompts par intention, différents) ;
  aucune réparation n'a été nécessaire.

## 8. Incidents de l'API (offre gratuite Google AI Studio)

| Campagne | Appels réussis | dont après réessai | Abandonnés | 429 | 503 | 504 | Attente de réessai | Temps perdu |
|---|---|---|---|---|---|---|---|---|
| test_final_gemma | 1 801 | 1 302 | 32 | 83 | 4 961 | 17 | 2 334,7 min | 3 321,1 min (74 % du temps d'attente du LLM) |
| cible_final_gemma | 92 | 56 | 3 | 21 | 189 | 0 | 88,9 min | 135,3 min (60 %) |
