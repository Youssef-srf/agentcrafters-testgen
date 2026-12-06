"""Exécution et validation d'une suite de tests générés (sans LLM).

Pour une liste de GeneratedTest :
1. la suite est assemblée en un fichier et exécutée 3 fois dans le bac à sable ;
2. un test est VALIDE s'il passe 3 fois sur 3 sur le code correct
   (tous ses cas, s'il est paramétré) ;
3. couverture et score de mutation sont mesurés sur les seuls tests valides
   (un test qui échoue déjà sur le code correct « tuerait » tous les mutants).

Si le fichier entier échoue (erreur de collecte, délai du conteneur dépassé),
chaque test est exécuté seul pour isoler le fautif.
Les rapports sont mémorisés par empreinte (source, suite) : configurations et
tours qui exécutent exactement la même suite ne relancent pas Docker.
"""

import hashlib
import threading

from pydantic import BaseModel

from testgen import config, sandbox
from testgen.mutation import ResultatMutation, analyser_mutation
from testgen.schemas import GeneratedTest

ENTETE = "import math\nimport pytest\n\nfrom solution import *  # noqa: F401,F403\n"
# Tests d'intégration (étape 8) : client HTTP de FastAPI, importé seulement s'il sert
# (l'en-tête des tests HumanEval reste identique, sans le coût d'import de FastAPI).
IMPORT_CLIENT = "from fastapi.testclient import TestClient\n"


def assembler(tests: list[GeneratedTest]) -> str:
    """Fichier de test complet : en-tête commun puis une fonction par test."""
    entete = ENTETE
    if any("TestClient" in t.code for t in tests):
        entete = ENTETE.replace("import pytest\n", "import pytest\n" + IMPORT_CLIENT)
    return entete + "".join("\n\n" + t.code.strip() + "\n" for t in tests)


def nom_fonction(nom_junit: str) -> str:
    """'test_x[1-2]' (cas paramétré) -> 'test_x'."""
    return nom_junit.split("[", 1)[0]


class RapportSuite(BaseModel):
    """Résultat de l'exécution d'une suite sur le code correct."""
    statuts: dict[str, list[str]] = {}    # fonction -> statut agrégé à chaque exécution
    messages: dict[str, str] = {}         # fonction -> message du premier échec
    valides: list[str] = []               # fonctions qui passent 3/3
    couverture: sandbox.Couverture | None = None
    mutation: ResultatMutation | None = None
    erreur: str = ""

    @property
    def taux_branches(self) -> float:
        return self.couverture.taux_branches if self.couverture and self.valides else 0.0

    @property
    def taux_lignes(self) -> float:
        return self.couverture.taux_lignes if self.couverture and self.valides else 0.0

    @property
    def score_mutation(self) -> float:
        return self.mutation.score if self.mutation and self.valides else 0.0


def _agreger(res: sandbox.ResultatSandbox, noms: list[str]) -> tuple[dict[str, list[str]], dict[str, str]]:
    """Statut par fonction et par exécution : 'passed' seulement si tous ses cas passent."""
    statuts = {n: [] for n in noms}
    messages: dict[str, str] = {}
    for run in res.runs:
        par_fonction: dict[str, str] = {}
        for t in run.tests:
            f = nom_fonction(t.nom)
            if f not in statuts:
                continue
            if t.statut != "passed":
                par_fonction[f] = t.statut
                messages.setdefault(f, t.message)
            else:
                par_fonction.setdefault(f, "passed")
        for n in noms:
            statuts[n].append(par_fonction.get(n, "absent"))
    return statuts, messages


def _executer_isoles(source: str, tests: list[GeneratedTest]) -> tuple[dict, dict]:
    """Chaque test seul dans son conteneur (cas rare : le fichier complet ne s'exécute pas)."""
    statuts, messages = {}, {}
    for t in tests:
        res = sandbox.run_in_sandbox(source, assembler([t]), repeats=config.NB_EXECUTIONS_VALIDATION,
                                     coverage=False)
        if res.erreur:
            statuts[t.nom] = ["error"] * config.NB_EXECUTIONS_VALIDATION
            messages[t.nom] = res.erreur[-1000:]
            continue
        s, m = _agreger(res, [t.nom])
        statuts.update(s)
        messages.update(m)
        if "absent" in s[t.nom]:
            messages.setdefault(t.nom, res.runs[0].sortie[-1000:])
    return statuts, messages


_memo: dict[str, RapportSuite] = {}
_verrou = threading.Lock()


def executer_suite(source: str, tests: list[GeneratedTest], *, mutation: bool = True) -> RapportSuite:
    """Valide la suite (3 exécutions), puis couverture et mutation des tests valides."""
    if not tests:
        return RapportSuite()
    cle = hashlib.sha256((source + "\0" + assembler(tests) + f"\0{mutation}").encode()).hexdigest()
    with _verrou:
        if cle in _memo:
            return _memo[cle]

    noms = [t.nom for t in tests]
    n = config.NB_EXECUTIONS_VALIDATION
    res = sandbox.run_in_sandbox(source, assembler(tests), repeats=n)
    statuts, messages = ({}, {}) if res.erreur else _agreger(res, noms)
    if res.erreur or all("absent" in s for s in statuts.values()):
        statuts, messages = _executer_isoles(source, tests)  # délai dépassé ou collecte impossible

    valides = [nom for nom in noms if statuts[nom] == ["passed"] * n]
    rapport = RapportSuite(statuts=statuts, messages=messages, valides=valides)
    if valides:
        suite_valide = [t for t in tests if t.nom in valides]
        if len(valides) == len(noms) and not res.erreur:
            rapport.couverture = res.couverture
        else:
            rapport.couverture = sandbox.run_in_sandbox(source, assembler(suite_valide)).couverture
        if mutation:
            rapport.mutation = analyser_mutation(source, assembler(suite_valide))
    with _verrou:
        _memo[cle] = rapport
    return rapport
