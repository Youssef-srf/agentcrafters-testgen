"""Vérité terrain de la cible d'intégration (étape 8) : bugs injectés et suite de référence.

Réservé à l'évaluation, comme eval/verite_terrain.py : jamais importé par src/testgen,
jamais exposé par le serveur MCP. Les agents ne voient que le code correct et SPEC.md.

Un bug est un patch au format diff unifié (targets/library_api/bugs/bug_0N.patch),
appliqué au code correct par appliquer_patch (sans outil externe).
"""

from pathlib import Path

from testgen import config, sandbox
from testgen.execution import assembler, nom_fonction
from testgen.schemas import GeneratedTest
from testgen.tasks import CIBLES

DOSSIER = config.RACINE / "targets" / "library_api"


def appliquer_patch(source: str, patch: str) -> str:
    """Applique un diff unifié : chaque bloc (contexte + lignes retirées) doit apparaître une seule fois."""
    lignes = source.splitlines(keepends=True)
    blocs, bloc = [], None
    for l in patch.splitlines(keepends=True):
        if l.startswith("@@"):
            bloc = ([], [])
            blocs.append(bloc)
        elif bloc is not None and l[:1] in (" ", "-", "+"):
            if l[:1] in (" ", "-"):
                bloc[0].append(l[1:])
            if l[:1] in (" ", "+"):
                bloc[1].append(l[1:])
    texte = "".join(lignes)
    for avant, apres in blocs:
        ancien, nouveau = "".join(avant), "".join(apres)
        if texte.count(ancien) != 1:
            raise ValueError("le patch ne s'applique pas (contexte introuvable ou ambigu)")
        texte = texte.replace(ancien, nouveau)
    return texte


def description_bug(chemin: Path) -> str:
    premiere = chemin.read_text(encoding="utf-8").splitlines()[0]
    return premiere.lstrip("# ").strip()


def versions_buggees(task_id: str = "library_api") -> dict[str, str]:
    """bug_0N -> code du service avec ce bug."""
    dossier, fichier, _ = CIBLES[task_id]
    correct = (dossier / fichier).read_text(encoding="utf-8")
    return {p.stem: appliquer_patch(correct, p.read_text(encoding="utf-8"))
            for p in sorted((dossier / "bugs").glob("bug_*.patch"))}


def tests_reference() -> str:
    return (DOSSIER / "tests_reference.py").read_text(encoding="utf-8")


def bug_detecte(source_buggee: str, fichier_tests: str, noms: set[str] | None = None) -> bool:
    """Au moins un test (parmi `noms`, s'ils sont donnés) échoue ou disparaît sur la version buggée."""
    res = sandbox.run_in_sandbox(source_buggee, fichier_tests, coverage=False)
    if res.erreur:
        return True   # la version buggée fait planter ou boucler la suite
    vus = {}
    for t in res.runs[0].tests:
        f = nom_fonction(t.nom)
        if noms is None or f in noms:
            vus[f] = vus.get(f, "passed") if t.statut == "passed" else t.statut
    return any(s != "passed" for s in vus.values()) or (noms is not None and len(vus) < len(noms))


def bugs_detectes(tests: list[GeneratedTest], task_id: str = "library_api") -> dict[str, bool]:
    """Pour une suite VERTE sur le code correct : quels bugs injectés fait-elle échouer ?"""
    fichier, noms = assembler(tests), {t.nom for t in tests}
    return {bug: bug_detecte(source, fichier, noms) for bug, source in versions_buggees(task_id).items()}
