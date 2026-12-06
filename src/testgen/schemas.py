"""Schémas pydantic des sorties de LLM (règle 4).

Les validateurs ne font que des vérifications de FORME (le code se lit, il ne
contient qu'une fonction de test, il vérifie quelque chose). Ils n'exécutent
rien : ast.parse lit le texte sans l'exécuter. Un message d'erreur précis est
renvoyé au modèle en cas d'échec.
"""

import ast
import re

from pydantic import BaseModel, Field, field_validator, model_validator

MOTIF_NOM_TEST = re.compile(r"^test_[A-Za-z0-9_]+$")


def _verifie_quelque_chose(fonction: ast.FunctionDef) -> bool:
    """Le test contient au moins un assert ou un pytest.raises / pytest.approx."""
    for noeud in ast.walk(fonction):
        if isinstance(noeud, ast.Assert):
            return True
        if isinstance(noeud, ast.Attribute) and noeud.attr in ("raises", "warns"):
            return True
    return False


class GeneratedTest(BaseModel):
    """Une fonction pytest, écrite pour une intention précise."""
    nom: str = Field(description="Nom de la fonction, commence par test_, descriptif (ex. test_liste_vide_renvoie_faux)")
    intention: str = Field(description="Le comportement vérifié, en une phrase")
    code: str = Field(description="Code Python complet de la fonction `def <nom>():`, imports éventuels DANS la fonction")

    @field_validator("nom")
    @classmethod
    def nom_pytest(cls, nom: str) -> str:
        if not MOTIF_NOM_TEST.match(nom):
            raise ValueError(f"le nom « {nom} » doit commencer par test_ et ne contenir que lettres, chiffres et _")
        return nom

    @model_validator(mode="after")
    def une_seule_fonction_de_test(self) -> "GeneratedTest":
        try:
            arbre = ast.parse(self.code)
        except SyntaxError as exc:
            raise ValueError(f"code de {self.nom} invalide : {exc.msg} (ligne {exc.lineno})") from exc
        noeuds = arbre.body
        if len(noeuds) != 1 or not isinstance(noeuds[0], ast.FunctionDef):
            raise ValueError(
                f"le code de {self.nom} doit contenir exactement UNE fonction `def {self.nom}(...)` et rien "
                "d'autre au niveau du module (mettre les imports à l'intérieur de la fonction)"
            )
        if noeuds[0].name != self.nom:
            raise ValueError(f"la fonction s'appelle {noeuds[0].name} mais le champ nom vaut {self.nom}")
        if not _verifie_quelque_chose(noeuds[0]):
            raise ValueError(f"{self.nom} ne vérifie rien : il faut au moins un assert ou pytest.raises")
        return self


class SuiteGeneree(BaseModel):
    """Sortie du générateur dans les configurations A, B, C."""
    tests: list[GeneratedTest] = Field(min_length=1, max_length=12)

    @model_validator(mode="after")
    def noms_uniques(self) -> "SuiteGeneree":
        noms = [t.nom for t in self.tests]
        doublons = sorted({n for n in noms if noms.count(n) > 1})
        if doublons:
            raise ValueError(f"noms de tests en double : {', '.join(doublons)}")
        return self

