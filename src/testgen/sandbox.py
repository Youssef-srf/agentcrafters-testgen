"""Exécution de tests dans le bac à sable Docker (règles 1 et 2).

Le code à tester et les tests sont du TEXTE : ils sont compressés et transmis
au conteneur dans une variable d'environnement (aucun montage de fichier de
l'hôte), puis écrits dans /work et exécutés par docker/runner/run.py.
Rien n'est jamais exécuté sur l'hôte.
"""

import base64
import hashlib
import json
import zlib
from functools import lru_cache

import docker
from docker.errors import ImageNotFound
from pydantic import BaseModel
from requests.exceptions import ConnectionError as RequestsConnectionError
from requests.exceptions import ReadTimeout

from testgen import config

MARQUEUR = "@@TESTGEN_RESULT@@"
# Une variable d'environnement Linux est limitée à 128 Ko : on garde une marge.
TAILLE_MAX_PAYLOAD = 120_000


class ResultatTest(BaseModel):
    nom: str
    statut: str  # passed | failed | error | skipped
    message: str = ""


class Execution(BaseModel):
    """Une exécution complète de pytest dans le conteneur."""
    code_retour: int
    tests: list[ResultatTest]
    sortie: str = ""


class Couverture(BaseModel):
    lignes_couvertes: int
    lignes_totales: int
    branches_couvertes: int
    branches_totales: int
    lignes_manquantes: list[int] = []
    branches_manquantes: list[list[int]] = []  # paires [ligne_depart, ligne_arrivee]
    lignes_executees: list[int] = []
    branches_executees: list[list[int]] = []

    @property
    def taux_lignes(self) -> float:
        return self.lignes_couvertes / self.lignes_totales if self.lignes_totales else 0.0

    @property
    def taux_branches(self) -> float:
        # Une fonction sans branche est entièrement couverte en branches.
        return self.branches_couvertes / self.branches_totales if self.branches_totales else 1.0


class ResultatSandbox(BaseModel):
    runs: list[Execution] = []
    couverture: Couverture | None = None
    delai_depasse: bool = False   # le conteneur a dépassé SANDBOX_TIMEOUT_S
    erreur: str = ""              # erreur du conteneur (sortie illisible, plantage…)

    def statut_test(self, nom: str) -> list[str]:
        """Statut d'un test à chacune des exécutions (ex. ['passed'] * 3)."""
        return [next((t.statut for t in r.tests if t.nom == nom), "absent") for r in self.runs]


def _client() -> docker.DockerClient:
    return docker.from_env()


CRLF, LF = bytes([13, 10]), bytes([10])


def empreinte_docker() -> str:
    """Empreinte du Dockerfile et du runner : change dès que l'un d'eux est modifié."""
    h = hashlib.sha256()
    for fichier in sorted(config.DOSSIER_DOCKER.rglob("*")):
        if fichier.is_file() and "__pycache__" not in fichier.parts:
            h.update(fichier.relative_to(config.DOSSIER_DOCKER).as_posix().encode())
            # fins de ligne normalisées : même empreinte quel que soit l'OS
            h.update(fichier.read_bytes().replace(CRLF, LF))
    return h.hexdigest()[:16]


@lru_cache(maxsize=1)
def image_sandbox() -> str:
    """Nom complet de l'image : une étiquette par version de docker/.

    Reconstruire l'image ne remplace donc jamais celle d'une campagne en cours.
    """
    return f"{config.SANDBOX_IMAGE}:{empreinte_docker()}"


def construire_image() -> None:
    """Construit l'image du bac à sable à partir de docker/sandbox.Dockerfile."""
    _client().images.build(
        path=str(config.DOSSIER_DOCKER),
        dockerfile="sandbox.Dockerfile",
        tag=image_sandbox(),
        labels={"testgen.empreinte": empreinte_docker()},
        rm=True,
    )
    _verifier_image.cache_clear()
    image_sandbox.cache_clear()


def image_a_jour() -> bool:
    try:
        image = _client().images.get(image_sandbox())
    except ImageNotFound:
        return False
    return (image.labels or {}).get("testgen.empreinte") == empreinte_docker()


@lru_cache(maxsize=1)
def _verifier_image() -> None:
    if not image_a_jour():
        raise RuntimeError(
            f"Image {image_sandbox()} absente (docker/ a changé) : "
            "lancez `uv run testgen build-sandbox`."
        )


def _executer_conteneur(payload: dict, timeout_s: int) -> tuple[dict | None, str, bool]:
    """Lance UN conteneur neuf et isolé avec ce payload.

    Renvoie (résultat JSON du runner ou None, message d'erreur, délai dépassé).
    """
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
        erreurs = conteneur.logs(stdout=False, stderr=True).decode("utf-8", "replace")
    finally:
        conteneur.remove(force=True)

    for ligne in reversed(sortie.splitlines()):
        if ligne.startswith(MARQUEUR):
            return json.loads(ligne[len(MARQUEUR):]), "", False
    return None, (erreurs or sortie)[-2000:] or "aucune sortie du conteneur", False


def run_in_sandbox(
    source: str,
    tests: str,
    *,
    module: str = "solution",
    repeats: int = 1,
    coverage: bool = True,
    timeout_s: int = config.SANDBOX_TIMEOUT_S,
    per_test_timeout: int = config.PYTEST_TIMEOUT_S,
    fichiers_annexes: dict[str, str] | None = None,
) -> ResultatSandbox:
    """Exécute `tests` contre `source` dans un conteneur neuf et isolé.

    `source` est enregistré sous `{module}.py`, `tests` sous `test_{module}.py`.
    Renvoie les statuts de chaque test pour chaque répétition et la couverture
    (lignes et branches) mesurée à la première exécution.
    """
    fichier_test = f"test_{module}.py"
    payload = {
        "mode": "tests",
        "files": {f"{module}.py": source, fichier_test: tests, **(fichiers_annexes or {})},
        "test_file": fichier_test,
        "module": module,
        "repeats": repeats,
        "coverage": coverage,
        "per_test_timeout": per_test_timeout,
    }
    resultat, erreur, delai = _executer_conteneur(payload, timeout_s)
    if resultat is None:
        return ResultatSandbox(erreur=erreur, delai_depasse=delai)
    return ResultatSandbox.model_validate(resultat)


class ExecutionMutant(BaseModel):
    """Résultat des tests sur un mutant."""
    id: str
    tests: list[ResultatTest] = []
    code_retour: int = 0
    delai_depasse: bool = False


def run_mutants_in_sandbox(
    mutants: dict[str, str],
    tests: str,
    *,
    module: str = "solution",
    timeout_s: int = config.SANDBOX_TIMEOUT_S,
    per_test_timeout: int = config.PYTEST_TIMEOUT_S,
) -> dict[str, ExecutionMutant]:
    """Exécute `tests` contre chaque mutant ({id: source}).

    Un conteneur traite autant de mutants que son budget de temps le permet ; le
    runner renvoie la liste des mutants non traités, relancés dans un conteneur
    neuf. Chaque mutant est testé dans un processus pytest séparé.
    """
    fichier_test = f"test_{module}.py"
    restants = list(mutants)
    resultats: dict[str, ExecutionMutant] = {}
    while restants:
        payload = {
            "mode": "mutants",
            "files": {fichier_test: tests},
            "test_file": fichier_test,
            "module": module,
            "per_test_timeout": per_test_timeout,
            "timeout_mutant_s": config.MUTANT_TIMEOUT_S,
            "budget_s": timeout_s - 5,  # marge pour le démarrage du conteneur
            "mutants": [{"id": i, "source": mutants[i]} for i in restants],
        }
        brut, erreur, _ = _executer_conteneur(payload, timeout_s)
        if brut is None:
            raise RuntimeError(f"échec de l'analyse de mutation : {erreur}")
        for m in brut["mutants"]:
            resultats[m["id"]] = ExecutionMutant.model_validate(m)
        if restants == brut["restants"]:  # garde-fou : aucun progrès
            raise RuntimeError("le conteneur n'a traité aucun mutant")
        restants = brut["restants"]
    return resultats


def run_couverture_par_test(
    source: str,
    tests: str,
    noms: list[str],
    *,
    module: str = "solution",
    timeout_s: int = config.SANDBOX_TIMEOUT_S,
    per_test_timeout: int = config.PYTEST_TIMEOUT_S,
) -> dict[str, Couverture | None]:
    """Couverture de chaque fonction de test exécutée seule ({nom: Couverture, None si délai dépassé}).

    Même découpage que pour les mutants : un conteneur traite autant de tests que
    son budget de temps le permet, le reste part dans un conteneur neuf.
    """
    fichier_test = f"test_{module}.py"
    restants = list(noms)
    resultats: dict[str, Couverture | None] = {}
    while restants:
        payload = {
            "mode": "par_test",
            "files": {f"{module}.py": source, fichier_test: tests},
            "test_file": fichier_test,
            "module": module,
            "per_test_timeout": per_test_timeout,
            "timeout_test_s": per_test_timeout + 5,
            "budget_s": timeout_s - 5,
            "tests": restants,
        }
        brut, erreur, _ = _executer_conteneur(payload, timeout_s)
        if brut is None:
            raise RuntimeError(f"échec de la couverture par test : {erreur}")
        for nom, cov in brut["par_test"].items():
            resultats[nom] = Couverture.model_validate(cov) if cov else None
        if restants == brut["restants"]:
            raise RuntimeError("le conteneur n'a mesuré aucun test")
        restants = brut["restants"]
    return resultats
