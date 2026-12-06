"""Programme exécuté DANS le conteneur du bac à sable.

Entrée : variable d'environnement TESTGEN_PAYLOAD = base64(zlib(JSON)), de la forme
    {
      "files": {"solution.py": "...", "test_solution.py": "..."},
      "test_file": "test_solution.py",
      "module": "solution",          # module dont on mesure la couverture
      "repeats": 3,                   # nombre d'exécutions (détection des tests instables)
      "coverage": true,
      "per_test_timeout": 5
    }

Sortie : une seule ligne sur stdout, préfixée par MARQUEUR, contenant le JSON du résultat.
La sortie de pytest est capturée et renvoyée tronquée dans le JSON.

Ce fichier n'importe que la bibliothèque standard : il ne dépend pas du paquet testgen.
"""

import base64
import json
import os
import subprocess
import sys
import xml.etree.ElementTree as ET
import zlib
from pathlib import Path

MARQUEUR = "@@TESTGEN_RESULT@@"
WORK = Path("/work")
MAX_SORTIE = 4000  # caractères de sortie pytest conservés


def lire_junit(chemin: Path) -> list[dict]:
    """Transforme le rapport JUnit XML de pytest en liste {nom, statut, message}."""
    if not chemin.exists():
        return []
    resultats = []
    for cas in ET.parse(chemin).getroot().iter("testcase"):
        statut, message = "passed", ""
        for balise in ("failure", "error", "skipped"):
            enfant = cas.find(balise)
            if enfant is not None:
                statut = {"failure": "failed", "error": "error", "skipped": "skipped"}[balise]
                message = (enfant.get("message") or "") + "\n" + (enfant.text or "")
                break
        resultats.append({"nom": cas.get("name"), "statut": statut, "message": message.strip()[:2000]})
    return resultats


def lire_couverture(chemin: Path, fichier_module: str) -> dict | None:
    """Extrait du rapport JSON de coverage.py les chiffres du module testé."""
    if not chemin.exists():
        return None
    donnees = json.loads(chemin.read_text())
    for nom, info in donnees.get("files", {}).items():
        if Path(nom).name == fichier_module:
            resume = info["summary"]
            return {
                "lignes_couvertes": resume["covered_lines"],
                "lignes_totales": resume["num_statements"],
                "branches_couvertes": resume.get("covered_branches", 0),
                "branches_totales": resume.get("num_branches", 0),
                "lignes_manquantes": info.get("missing_lines", []),
                "branches_manquantes": info.get("missing_branches", []),
            }
    # Module jamais importé par les tests : couverture nulle.
    return {
        "lignes_couvertes": 0, "lignes_totales": 0, "branches_couvertes": 0,
        "branches_totales": 0, "lignes_manquantes": [], "branches_manquantes": [],
    }


def main() -> None:
    payload = json.loads(zlib.decompress(base64.b64decode(os.environ.pop("TESTGEN_PAYLOAD"))))
    for nom, contenu in payload["files"].items():
        (WORK / nom).write_text(contenu)

    module = payload.get("module", "solution")
    runs = []
    couverture = None
    for i in range(int(payload.get("repeats", 1))):
        rapport = WORK / f"junit_{i}.xml"
        commande = [
            sys.executable, "-m", "pytest", payload["test_file"],
            "-q", "-p", "no:cacheprovider",
            f"--timeout={int(payload.get('per_test_timeout', 5))}",
            f"--junitxml={rapport}", "-o", "junit_family=xunit2",
        ]
        # La couverture n'est mesurée qu'à la première exécution.
        mesurer = i == 0 and payload.get("coverage", True)
        if mesurer:
            commande += [f"--cov={module}", "--cov-branch",
                         f"--cov-report=json:{WORK / 'cov.json'}", "--cov-report="]
        proc = subprocess.run(commande, cwd=WORK, capture_output=True, text=True)
        runs.append({
            "code_retour": proc.returncode,
            "tests": lire_junit(rapport),
            "sortie": (proc.stdout + proc.stderr)[-MAX_SORTIE:],
        })
        if mesurer:
            couverture = lire_couverture(WORK / "cov.json", f"{module}.py")

    print(MARQUEUR + json.dumps({"runs": runs, "couverture": couverture}))


if __name__ == "__main__":
    main()
