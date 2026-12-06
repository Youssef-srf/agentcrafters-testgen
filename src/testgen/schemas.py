"""Schémas pydantic des sorties de LLM (règle 4).

Les validateurs ne font que des vérifications de FORME (le code se lit, il ne
contient qu'une fonction de test, il vérifie quelque chose). Ils n'exécutent
rien : ast.parse lit le texte sans l'exécuter. Un message d'erreur précis est
renvoyé au modèle en cas d'échec.
"""

import ast
import re
from typing import Literal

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


# --- Agents des configurations D et E (étape 6) -------------------------------------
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


class TestIntent(BaseModel):
    """Une intention de test proposée par l'Analyste."""
    __test__ = False  # pas une classe de test pytest malgré son nom

    cible: str = Field(description="Ce qui est visé : 'ligne 12', 'branche 10->14', 'mutant m03' ou 'cas limite'")
    comportement: str = Field(description="Le comportement à vérifier, en une phrase")
    entree: str = Field(description="L'entrée à utiliser, en Python (ex. [1.0, 1.05], 0.1)")
    attendu: str = Field(description="Le résultat attendu D'APRÈS LA SPÉCIFICATION, avec le raisonnement")


class ListeIntentions(BaseModel):
    intentions: list[TestIntent] = Field(min_length=1, max_length=5)


class Rubric(BaseModel):
    """Grille du Critique pour un test qui passe. La somme est calculée par le code (règle 5)."""
    affirme_un_comportement: bool = Field(description="Le test vérifie un résultat précis (pas seulement 'ne plante pas')")
    oracle_issu_de_la_spec: bool = Field(description="La valeur attendue découle de la spécification, pas du code")
    deterministe: bool = Field(description="Aucun aléa, heure, réseau ou fichier ; même résultat à chaque fois")
    un_seul_comportement: bool = Field(description="Le test vérifie un seul comportement")
    nom_descriptif: bool = Field(description="Le nom dit ce qui est vérifié")
    pas_de_doublon: bool = Field(description="Le test n'est pas redondant avec un test déjà accepté")
    commentaire: str = Field(description="Justification courte")

    @property
    def score(self) -> int:
        return sum([self.affirme_un_comportement, self.oracle_issu_de_la_spec, self.deterministe,
                    self.un_seul_comportement, self.nom_descriptif, self.pas_de_doublon])


class Repair(BaseModel):
    """Sortie du Critique pour un test qui échoue sur le code correct."""
    diagnostic: str = Field(description="Pourquoi le test échoue (oracle faux, entrée invalide, erreur de syntaxe...)")
    decision: Literal["corriger", "abandonner"]
    test_corrige: GeneratedTest | None = Field(default=None, description="Le test corrigé, même nom (si decision = corriger)")

    @model_validator(mode="after")
    def test_si_correction(self) -> "Repair":
        if self.decision == "corriger" and self.test_corrige is None:
            raise ValueError("decision = 'corriger' exige test_corrige")
        if self.decision == "abandonner":
            self.test_corrige = None
        return self
