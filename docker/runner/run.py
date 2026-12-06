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

Mode "mutants" : au lieu de "repeats"/"coverage", une liste
      "mutants": [{"id": "m01", "source": "..."}], "budget_s", "timeout_mutant_s".
Chaque mutant remplace {module}.py puis pytest est relancé dans un nouveau
processus (pas de cache de module, pas de .pyc). Les mutants non traités faute
de temps sont renvoyés dans "restants" : l'hôte les relance dans un conteneur neuf.

Sortie : une seule ligne sur stdout, préfixée par MARQUEUR, contenant le JSON du résultat.
La sortie de pytest est capturée et renvoyée tronquée dans le JSON.

Ce fichier n'importe que la bibliothèque standard : il ne dépend pas du paquet testgen.
"""

import base64
import json
import os
import subprocess
import sys
import time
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
                "lignes_executees": info.get("executed_lines", []),
                "branches_executees": info.get("executed_branches", []),
            }
    # Module jamais importé par les tests : couverture nulle.
    return {
        "lignes_couvertes": 0, "lignes_totales": 0, "branches_couvertes": 0,
        "branches_totales": 0, "lignes_manquantes": [], "branches_manquantes": [],
        "lignes_executees": [], "branches_executees": [],
    }


def commande_pytest(payload: dict, rapport: Path) -> list[str]:
    return [
        sys.executable, "-m", "pytest", payload["test_file"],
        "-q", "-p", "no:cacheprovider",
        f"--timeout={int(payload.get('per_test_timeout', 5))}",
        f"--junitxml={rapport}", "-o", "junit_family=xunit2",
    ]


def executer_mutants(payload: dict) -> dict:
    """Lance les tests sur chaque mutant tant que le budget de temps le permet."""
    debut = time.monotonic()
    budget = float(payload["budget_s"])
    limite = float(payload["timeout_mutant_s"])
    resultats, restants = [], []
    for k, mutant in enumerate(payload["mutants"]):
        # Toujours traiter au moins un mutant, puis ne commencer que si le pire cas tient.
        if resultats and time.monotonic() - debut + limite > budget:
            restants = [m["id"] for m in payload["mutants"][k:]]
            break
        (WORK / f"{payload['module']}.py").write_text(mutant["source"])
        rapport = WORK / f"junit_{k}.xml"
        try:
            proc = subprocess.run(commande_pytest(payload, rapport), cwd=WORK,
                                  capture_output=True, text=True, timeout=limite)
            resultats.append({"id": mutant["id"], "tests": lire_junit(rapport),
                              "code_retour": proc.returncode, "delai_depasse": False})
        except subprocess.TimeoutExpired:
            resultats.append({"id": mutant["id"], "tests": [], "code_retour": -1, "delai_depasse": True})
    return {"mutants": resultats, "restants": restants}


def couverture_par_test(payload: dict) -> dict:
    """Couverture de chaque fonction de test exécutée SEULE (pour mesurer son apport propre)."""
    debut = time.monotonic()
    budget = float(payload["budget_s"])
    limite = float(payload["timeout_test_s"])
    module = payload["module"]
    resultats, restants = {}, []
    for k, nom in enumerate(payload["tests"]):
        if resultats and time.monotonic() - debut + limite > budget:
            restants = payload["tests"][k:]
            break
        fichier_cov = WORK / f"cov_{k}.json"
        commande = commande_pytest(payload, WORK / f"junit_t{k}.xml")
        commande[3] = f"{payload['test_file']}::{nom}"  # ne sélectionne que cette fonction
        commande += [f"--cov={module}", "--cov-branch", f"--cov-report=json:{fichier_cov}", "--cov-report="]
        try:
            subprocess.run(commande, cwd=WORK, capture_output=True, text=True, timeout=limite)
            resultats[nom] = lire_couverture(fichier_cov, f"{module}.py")
        except subprocess.TimeoutExpired:
            resultats[nom] = None
    return {"par_test": resultats, "restants": restants}


def main() -> None:
    payload = json.loads(zlib.decompress(base64.b64decode(os.environ.pop("TESTGEN_PAYLOAD"))))
    for nom, contenu in payload["files"].items():
        (WORK / nom).write_text(contenu)

    if payload.get("mode") == "mutants":
        print(MARQUEUR + json.dumps(executer_mutants(payload)))
        return
    if payload.get("mode") == "par_test":
        print(MARQUEUR + json.dumps(couverture_par_test(payload)))
        return

    module = payload.get("module", "solution")
    runs = []
    couverture = None
    for i in range(int(payload.get("repeats", 1))):
        rapport = WORK / f"junit_{i}.xml"
        commande = commande_pytest(payload, rapport)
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
