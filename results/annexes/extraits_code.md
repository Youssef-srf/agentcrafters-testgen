# Extraits du code actuel (pour le rapport)

Code copié du dépôt (commit courant), raccourci : les docstrings longues sont réduites et les coupes sont
marquées `# [...]`. Rien n'est réécrit.

## 1. Plan du superviseur : registre fermé des agents

Fichier `src/testgen/schemas.py` : type `AgentRegistre`, classe `Plan`, validateur `ordre_coherent`.
Il n'existe pas de classe `Step` : une étape est un nom d'agent pris dans le registre fermé.

```python
AgentRegistre = Literal["analyste", "generateur", "executeur", "critique"]


class Plan(BaseModel):
    """Sortie du Superviseur : les étapes du tour, choisies dans un registre FERMÉ."""
    etapes: list[AgentRegistre] = Field(min_length=1, max_length=6,
                                        description="Agents à appeler dans l'ordre pour ce tour")
    justification: str = Field(description="Pourquoi ce plan, en une ou deux phrases")

    @model_validator(mode="after")
    def ordre_coherent(self) -> "Plan":
        e = self.etapes
        if "generateur" in e and "executeur" not in e[e.index("generateur"):]:
            raise ValueError("après 'generateur', il faut 'executeur' (un test non exécuté ne peut pas être jugé)")
        if "executeur" in e and "critique" not in e[e.index("executeur"):]:
            raise ValueError("après 'executeur', il faut 'critique' (aucun test n'est accepté sans grille)")
        if "critique" in e and "executeur" not in e[: e.index("critique")]:
            raise ValueError("'critique' doit suivre 'executeur' dans le même tour")
        return self
```

## 2. Décision d'acceptation d'un test (règle 5)

Fichier `src/testgen/filtre.py` : fonction `decider` (il n'existe pas de fonction `accepter`), avec
`passe_3_sur_3` et `gain`. Le score de la grille est la propriété `Rubric.score` (somme des 6 booléens,
`src/testgen/schemas.py`) ; `SCORE_GRILLE_MIN = 5` et `NB_EXECUTIONS_VALIDATION = 3` (`config.py`).

```python
def gain(apport: Apport, etat: EtatSuite) -> tuple[int, int]:
    """(nouvelles branches, nouveaux mutants tués) qu'apporterait ce test."""
    return len(apport.branches - etat.branches), len(apport.mutants - etat.mutants_tues)


def passe_3_sur_3(rapport: ExecReport, nom: str) -> bool:
    return rapport.statuts.get(nom) == ["passed"] * config.NB_EXECUTIONS_VALIDATION


def decider(candidats, rapport, rubriques, etat) -> tuple[list[Decision], EtatSuite]:
    nouvel_etat = EtatSuite(...)   # [...] tests déjà acceptés, remesurés
    ordre = sorted(candidats, key=lambda t: gain(rapport.apports[t.nom], nouvel_etat) if t.nom in rapport.apports
                   else (-1, -1), reverse=True)
    decisions = []
    for t in ordre:
        if not passe_3_sur_3(rapport, t.nom):
            decisions.append(Decision(nom=t.nom, accepte=False, motif="échoue sur le code correct"))
            continue
        rubrique = rubriques.get(t.nom)
        if rubrique is None:
            decisions.append(Decision(nom=t.nom, accepte=False, motif="non évalué par le critique"))
            continue
        if rubrique.score < config.SCORE_GRILLE_MIN:
            decisions.append(Decision(nom=t.nom, accepte=False, score=rubrique.score,
                                      motif=f"grille {rubrique.score}/6 < {config.SCORE_GRILLE_MIN}"))
            continue
        branches, mutants = gain(rapport.apports[t.nom], nouvel_etat)
        if not branches and not mutants:
            decisions.append(Decision(nom=t.nom, accepte=False, score=rubrique.score,
                                      motif="aucune nouvelle branche ni nouveau mutant tué"))
            continue
        nouvel_etat.acceptes.append(t)   # la suite est mise à jour : deux tests redondants ne passent pas
        nouvel_etat.apports[t.nom] = rapport.apports[t.nom]
        decisions.append(Decision(nom=t.nom, accepte=True, motif="accepté", score=rubrique.score,
                                  branches_gagnees=branches, mutants_gagnes=mutants))
    return decisions, nouvel_etat
```

## 3. Tool MCP `run_tests`

Fichier `src/testgen/mcp_server/server.py` : fonction `run_tests`, enregistrée par `@serveur.tool()`
(`serveur` est une instance de `MCPServer`, SDK `mcp` v2).
**Il n'y a pas de paramètre `repeat` à borner** : le nombre d'exécutions est fixé côté serveur à
`NB_EXECUTIONS_VALIDATION = 3` (dans `executer_suite`, `src/testgen/execution.py`), le client ne peut pas
le changer. Le tool reçoit un `task_id`, jamais du code à tester (règle 7).

```python
class ResultatTests(BaseModel):
    task_id: str
    rapport: RapportSuite                          # statuts x3, messages, valides, couverture d'ensemble
    par_test: dict[str, sandbox.Couverture | None] = {}   # couverture de chaque test exécuté seul


@serveur.tool()
def run_tests(task_id: str, tests: list[GeneratedTest], couverture_par_test: list[str] | None = None) -> ResultatTests:
    """Exécute les tests 3 fois sur le code correct. Un test est valide s'il passe 3/3.

    couverture_par_test : noms de tests valides dont on veut aussi la couverture propre (test exécuté seul).
    """
    tache = _tache(task_id)
    rapport = executer_suite(tache.source, tests, mutation=False)
    par_test = {}
    noms = [n for n in (couverture_par_test or []) if n in rapport.valides]
    if noms:
        valides = [t for t in tests if t.nom in rapport.valides]
        par_test = sandbox.run_couverture_par_test(tache.source, assembler(valides), noms)
    return ResultatTests(task_id=task_id, rapport=rapport, par_test=par_test)
```

## 4. Lancement du conteneur et passage de `TESTGEN_PAYLOAD`

Fichier `src/testgen/sandbox.py` : fonction `_executer_conteneur` (appelée par `run_in_sandbox`,
`run_mutants_in_sandbox` et `run_couverture_par_test`). Constantes : `MARQUEUR = "@@TESTGEN_RESULT@@"`,
`TAILLE_MAX_PAYLOAD = 120_000` ; limites dans `config.py` (512m, 1 CPU, 128 processus, tmpfs 64m,
utilisateur 1000:1000, 30 s). Le payload contient les fichiers (`solution.py`, `test_solution.py`) et les
options (`repeats`, `coverage`, `per_test_timeout` = 5 s). Dans le conteneur, `docker/runner/run.py` fait
`json.loads(zlib.decompress(base64.b64decode(os.environ.pop("TESTGEN_PAYLOAD"))))`.

```python
def _executer_conteneur(payload: dict, timeout_s: int) -> tuple[dict | None, str, bool]:
    _verifier_image()
    encode = base64.b64encode(zlib.compress(json.dumps(payload).encode("utf-8"), 9)).decode("ascii")
    if len(encode) > TAILLE_MAX_PAYLOAD:
        return None, f"payload trop gros ({len(encode)} octets compressés)", False

    conteneur = _client().containers.create(
        image_sandbox(),
        network_disabled=True,                       # aucun réseau
        mem_limit=config.SANDBOX_MEMOIRE,            # 512 Mo
        memswap_limit=config.SANDBOX_MEMOIRE,        # pas de swap en plus
        nano_cpus=int(config.SANDBOX_CPUS * 1e9),    # 1 CPU
        pids_limit=config.SANDBOX_PIDS_MAX,          # 128 processus
        read_only=True,                              # racine en lecture seule
        tmpfs={"/work": f"rw,size={config.SANDBOX_TMPFS_TAILLE},mode=1777"},
        user=config.SANDBOX_UTILISATEUR,             # non root
        cap_drop=["ALL"],
        security_opt=["no-new-privileges"],
        environment={"TESTGEN_PAYLOAD": encode},     # seule donnée transmise ; aucun secret
    )
    try:
        conteneur.start()
        try:
            conteneur.wait(timeout=timeout_s)
        except (ReadTimeout, RequestsConnectionError):
            conteneur.kill()
            return None, f"délai de {timeout_s} s dépassé", True
        sortie = conteneur.logs(stdout=True, stderr=False).decode("utf-8", "replace")
        # [...] stderr gardé pour le message d'erreur
    finally:
        conteneur.remove(force=True)
    for ligne in reversed(sortie.splitlines()):      # résultat JSON : ligne préfixée par MARQUEUR
        if ligne.startswith(MARQUEUR):
            return json.loads(ligne[len(MARQUEUR):]), "", False
    # [...] sinon : aucun résultat, message d'erreur
```

## 5. Appel structuré au LLM

Fichier `src/testgen/llm.py` : fonction `appeler_structure`. `MAX_RELANCES_VALIDATION = 2` (`config.py`),
donc 3 requêtes au plus. L'empreinte du cache (`_cle`) couvre modèle, système, conversation, schéma,
température et répétition ; chaque essai (même en cache) est compté dans le budget et tracé.

```python
def appeler_structure(agent, prompt, schema: type[T], *, modele=None, systeme=None, temperature=0.2,
                      budget: Budget | None = None, repetition: int = 0) -> T:
    modele = modele or config.modele_pour(agent)   # [...] secours Ollama hors résultats
    schema_json = schema.model_json_schema()
    premier = prompt if schema_natif(modele) else prompt + consigne_schema(schema_json)
    conversation = [{"role": "user", "texte": premier}]
    for tentative in range(1 + config.MAX_RELANCES_VALIDATION):
        if budget is not None:
            budget.consommer(agent)                  # BudgetEpuise si le budget (12 appels) est épuisé
        cle = _cle(modele, systeme, conversation, schema_json, temperature, repetition)
        en_cache = _cache_lire(cle)
        if en_cache:
            texte, jetons = en_cache
        else:
            texte, jetons = _appeler_api(agent, modele, systeme, conversation, schema_json, temperature)
            _cache_ecrire(cle, texte, jetons)
        try:
            objet = schema.model_validate_json(extraire_json(texte))
            erreur = None
        except ValidationError as exc:
            objet, erreur = None, exc
        tracer(agent, "llm", ...)                    # [...] une ligne JSONL (règle 9)
        if erreur is None:
            return objet
        # Relance COURTE : prompt initial + dernière réponse fautive + son erreur exacte.
        conversation = [
            {"role": "user", "texte": premier},
            {"role": "model", "texte": texte},
            {"role": "user", "texte": message_erreur_validation(erreur)},
        ]
    raise ErreurSortieLLM(f"{agent} : sortie invalide après {config.MAX_RELANCES_VALIDATION} relances : {erreur}")
```
