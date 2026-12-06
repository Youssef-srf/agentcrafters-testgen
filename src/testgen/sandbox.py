"""Exécution de tests dans le bac à sable Docker (règles 1 et 2).

Le code à tester et les tests sont du TEXTE : ils sont compressés et transmis
au conteneur dans une variable d'environnement (aucun montage de fichier de
l'hôte), puis écrits dans /work et exécutés par docker/runner/run.py.
Rien n'est jamais exécuté sur l'hôte.
"""

import base64
import json
import zlib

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


def construire_image() -> None:
    """Construit l'image du bac à sable à partir de docker/sandbox.Dockerfile."""
    _client().images.build(
        path=str(config.DOSSIER_DOCKER),
        dockerfile="sandbox.Dockerfile",
        tag=config.SANDBOX_IMAGE,
        rm=True,
    )


def image_presente() -> bool:
    try:
        _client().images.get(config.SANDBOX_IMAGE)
        return True
    except ImageNotFound:
        return False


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
        "files": {f"{module}.py": source, fichier_test: tests, **(fichiers_annexes or {})},
        "test_file": fichier_test,
        "module": module,
        "repeats": repeats,
        "coverage": coverage,
        "per_test_timeout": per_test_timeout,
    }

    encode = base64.b64encode(zlib.compress(json.dumps(payload).encode("utf-8"), 9)).decode("ascii")
    if len(encode) > TAILLE_MAX_PAYLOAD:
        return ResultatSandbox(erreur=f"payload trop gros ({len(encode)} octets compressés)")

    conteneur = _client().containers.create(
        config.SANDBOX_IMAGE,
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
            return ResultatSandbox(delai_depasse=True, erreur=f"délai de {timeout_s} s dépassé")
        sortie = conteneur.logs(stdout=True, stderr=False).decode("utf-8", "replace")
        erreurs = conteneur.logs(stdout=False, stderr=True).decode("utf-8", "replace")
    finally:
        conteneur.remove(force=True)

    for ligne in reversed(sortie.splitlines()):
        if ligne.startswith(MARQUEUR):
            return ResultatSandbox.model_validate_json(ligne[len(MARQUEUR):])
    return ResultatSandbox(erreur=(erreurs or sortie)[-2000:] or "aucune sortie du conteneur")
