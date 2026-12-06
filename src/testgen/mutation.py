"""Test de mutation : 6 opérateurs `ast`, exécution dans le bac à sable, score.

Un mutant est une copie du code avec UNE petite modification (ex. `<` devient `<=`).
Un bon jeu de tests doit échouer sur le mutant : on dit qu'il le « tue ».
Score de mutation = mutants tués / mutants générés.

Générer un mutant ne demande que d'analyser le texte (ast.parse) : rien n'est
exécuté sur l'hôte. L'exécution des tests sur les mutants a lieu dans Docker.

Les mutants sont produits par remplacement dans le TEXTE source, à la position
du nœud AST : le reste du fichier (commentaires, mise en forme, numéros de
ligne) est conservé, donc les diffs sont lisibles et les lignes correspondent.
"""

import ast
import copy
import difflib

from pydantic import BaseModel

from testgen import sandbox

# --- Les 6 opérateurs ----------------------------------------------------------
COMPARAISON = {
    ast.Lt: ast.LtE, ast.LtE: ast.Lt, ast.Gt: ast.GtE, ast.GtE: ast.Gt,
    ast.Eq: ast.NotEq, ast.NotEq: ast.Eq, ast.Is: ast.IsNot, ast.IsNot: ast.Is,
    ast.In: ast.NotIn, ast.NotIn: ast.In,
}
ARITHMETIQUE = {
    ast.Add: ast.Sub, ast.Sub: ast.Add, ast.Mult: ast.Div, ast.Div: ast.Mult,
    ast.FloorDiv: ast.Mult, ast.Mod: ast.FloorDiv, ast.Pow: ast.Mult,
}
OPERATEURS = ("comparaison", "arithmetique", "booleen", "constante", "condition", "retour")


class Mutant(BaseModel):
    id: str            # ex. "m03"
    operateur: str     # un des OPERATEURS
    ligne: int
    description: str   # ex. "comparaison l.9 : `distance < threshold` -> `distance <= threshold`"
    source: str = ""   # code complet du mutant (non transmis aux agents par le serveur MCP)
    diff: str          # diff unifié avec le code d'origine


class _Site(BaseModel):
    """Un endroit du code où un opérateur s'applique, et le texte de remplacement."""
    operateur: str
    noeud_debut: tuple[int, int]   # (ligne, colonne en octets UTF-8)
    noeud_fin: tuple[int, int]
    remplacement: str


def _parents(arbre: ast.AST) -> dict[ast.AST, ast.AST]:
    return {enfant: parent for parent in ast.walk(arbre) for enfant in ast.iter_child_nodes(parent)}


def _est_docstring(noeud: ast.AST, parents: dict) -> bool:
    parent = parents.get(noeud)
    if not isinstance(parent, ast.Expr):
        return False
    conteneur = parents.get(parent)
    return (
        isinstance(conteneur, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
        and conteneur.body[0] is parent
    )


def _dans_annotation_ou_fstring(noeud: ast.AST, parents: dict) -> bool:
    """Vrai si le nœud est dans une annotation de type ou une f-string (positions peu fiables)."""
    courant = noeud
    while courant in parents:
        parent = parents[courant]
        if isinstance(parent, ast.JoinedStr):
            return True
        if isinstance(parent, ast.arg) and parent.annotation is courant:
            return True
        if isinstance(parent, (ast.FunctionDef, ast.AsyncFunctionDef)) and parent.returns is courant:
            return True
        if isinstance(parent, ast.AnnAssign) and parent.annotation is courant:
            return True
        courant = parent
    return False


# Parents dans lesquels une expression remplacée doit être parenthésée (priorité des opérateurs).
PARENTS_A_PRIORITE = (ast.BinOp, ast.UnaryOp, ast.BoolOp, ast.Compare, ast.Attribute,
                      ast.Subscript, ast.IfExp, ast.Starred, ast.Await, ast.Lambda)


def _texte(nouveau: ast.expr, ancien: ast.AST, parents: dict) -> str:
    """Texte de remplacement, parenthésé seulement si l'ancien nœud est imbriqué dans un opérateur."""
    texte = ast.unparse(nouveau)
    atomique = isinstance(nouveau, (ast.Name, ast.Constant, ast.Call, ast.Attribute, ast.Subscript))
    return f"({texte})" if isinstance(parents.get(ancien), PARENTS_A_PRIORITE) and not atomique else texte


def _constante_mutee(valeur) -> object | None:
    if isinstance(valeur, bool):
        return not valeur
    if isinstance(valeur, (int, float)):
        return valeur + 1
    if isinstance(valeur, str):
        return "" if valeur else "x"
    return None  # None, bytes, Ellipsis : pas de mutation


def _sites(arbre: ast.AST) -> list[_Site]:
    parents = _parents(arbre)
    sites: list[_Site] = []

    def ajouter(operateur: str, noeud: ast.AST, remplacement: str) -> None:
        if _dans_annotation_ou_fstring(noeud, parents):
            return
        sites.append(_Site(
            operateur=operateur,
            noeud_debut=(noeud.lineno, noeud.col_offset),
            noeud_fin=(noeud.end_lineno, noeud.end_col_offset),
            remplacement=remplacement,
        ))

    for noeud in ast.walk(arbre):
        # 1. comparaison : un mutant par opérateur de la chaîne (a < b < c a deux sites)
        if isinstance(noeud, ast.Compare):
            for i, op in enumerate(noeud.ops):
                if type(op) in COMPARAISON:
                    mute = copy.deepcopy(noeud)
                    mute.ops[i] = COMPARAISON[type(op)]()
                    ajouter("comparaison", noeud, _texte(mute, noeud, parents))

        # 2. arithmétique : opérations binaires et affectations augmentées (x += 1)
        elif isinstance(noeud, ast.BinOp) and type(noeud.op) in ARITHMETIQUE:
            mute = copy.deepcopy(noeud)
            mute.op = ARITHMETIQUE[type(noeud.op)]()
            ajouter("arithmetique", noeud, _texte(mute, noeud, parents))
        elif isinstance(noeud, ast.AugAssign) and type(noeud.op) in ARITHMETIQUE:
            mute = copy.deepcopy(noeud)
            mute.op = ARITHMETIQUE[type(noeud.op)]()
            ajouter("arithmetique", noeud, ast.unparse(mute))

        # 3. booléen : and <-> or, suppression de not
        elif isinstance(noeud, ast.BoolOp):
            mute = copy.deepcopy(noeud)
            mute.op = ast.Or() if isinstance(noeud.op, ast.And) else ast.And()
            ajouter("booleen", noeud, _texte(mute, noeud, parents))
        elif isinstance(noeud, ast.UnaryOp) and isinstance(noeud.op, ast.Not):
            ajouter("booleen", noeud, _texte(noeud.operand, noeud, parents))

        # 4. constante : True <-> False, n -> n + 1, chaîne vidée (docstrings exclues)
        elif isinstance(noeud, ast.Constant) and not _est_docstring(noeud, parents):
            nouvelle = _constante_mutee(noeud.value)
            if nouvelle is not None:
                ajouter("constante", noeud, repr(nouvelle))

        # 6. retour : return expr -> return None
        elif isinstance(noeud, ast.Return) and noeud.value is not None:
            if not (isinstance(noeud.value, ast.Constant) and noeud.value.value is None):
                ajouter("retour", noeud, "return None")

        # 5. condition : négation du test des if / while / expressions conditionnelles / filtres
        tests = []
        if isinstance(noeud, (ast.If, ast.While, ast.IfExp)):
            tests = [noeud.test]
        elif isinstance(noeud, ast.comprehension):
            tests = list(noeud.ifs)
        for test in tests:
            ajouter("condition", test, f"not ({ast.unparse(test)})" if not isinstance(test, (ast.Name, ast.Call)) else f"not {ast.unparse(test)}")

    return sites


def _remplacer(source: str, site: _Site) -> str:
    """Remplace le segment [début, fin[ du source (colonnes AST en octets UTF-8)."""
    lignes = source.encode("utf-8").splitlines(keepends=True)
    decalages = [0]
    for l in lignes:
        decalages.append(decalages[-1] + len(l))
    octets = source.encode("utf-8")
    debut = decalages[site.noeud_debut[0] - 1] + site.noeud_debut[1]
    fin = decalages[site.noeud_fin[0] - 1] + site.noeud_fin[1]
    return (octets[:debut] + site.remplacement.encode("utf-8") + octets[fin:]).decode("utf-8")


def generer_mutants(source: str) -> list[Mutant]:
    """Tous les mutants d'un code source, un par site, sans doublon ni mutant invalide."""
    arbre = ast.parse(source)
    lignes_origine = source.splitlines()
    vus = {ast.dump(arbre)}
    mutants: list[Mutant] = []
    for site in sorted(_sites(arbre), key=lambda s: (s.noeud_debut, OPERATEURS.index(s.operateur))):
        code = _remplacer(source, site)
        try:
            empreinte = ast.dump(ast.parse(code))
        except SyntaxError:
            continue
        if empreinte in vus:  # mutant identique à l'original ou à un mutant déjà produit
            continue
        vus.add(empreinte)
        ancien = "\n".join(lignes_origine[site.noeud_debut[0] - 1: site.noeud_fin[0]]).strip()
        nouveau_lignes = code.splitlines()
        nouveau = nouveau_lignes[site.noeud_debut[0] - 1].strip() if site.noeud_debut[0] <= len(nouveau_lignes) else ""
        mutants.append(Mutant(
            id=f"m{len(mutants) + 1:02d}",
            operateur=site.operateur,
            ligne=site.noeud_debut[0],
            description=f"{site.operateur} l.{site.noeud_debut[0]} : `{ancien[:80]}` -> `{nouveau[:80]}`",
            source=code,
            diff="".join(difflib.unified_diff(
                source.splitlines(keepends=True), code.splitlines(keepends=True),
                fromfile="original", tofile="mutant", n=1,
            )),
        ))
    return mutants


# --- Analyse de mutation ------------------------------------------------------
class ResultatMutation(BaseModel):
    mutants: list[Mutant]
    tueurs: dict[str, list[str]]   # id du mutant -> noms des tests qui le tuent ([] = survivant)

    @property
    def tues(self) -> list[str]:
        return [m.id for m in self.mutants if self.tueurs[m.id]]

    @property
    def survivants(self) -> list[Mutant]:
        return [m for m in self.mutants if not self.tueurs[m.id]]

    @property
    def score(self) -> float:
        return len(self.tues) / len(self.mutants) if self.mutants else 1.0

    def score_par_operateur(self) -> dict[str, tuple[int, int]]:
        """operateur -> (tués, total)."""
        res = {}
        for op in OPERATEURS:
            ids = [m.id for m in self.mutants if m.operateur == op]
            res[op] = (sum(1 for i in ids if self.tueurs[i]), len(ids))
        return res


def _tueurs(execution: sandbox.ExecutionMutant, tests_valides: set[str] | None) -> list[str]:
    """Tests qui tuent le mutant. Délai dépassé ou erreur de collecte = tué par tout le fichier."""
    if execution.delai_depasse:
        return ["<delai_depasse>"]
    noms = {t.nom for t in execution.tests}
    # Aucun des tests attendus n'a tourné : le module muté n'a pas pu être importé.
    if not noms or (tests_valides is not None and not noms & tests_valides):
        return ["<erreur_collecte>"] if execution.code_retour != 0 else []
    return [
        t.nom for t in execution.tests
        if t.statut != "passed" and (tests_valides is None or t.nom in tests_valides)
    ]


def analyser_mutation(
    source: str,
    tests: str,
    *,
    mutants: list[Mutant] | None = None,
    tests_valides: set[str] | None = None,
) -> ResultatMutation:
    """Exécute `tests` sur tous les mutants de `source` (dans le bac à sable).

    `tests_valides` : si fourni, seuls ces tests comptent comme tueurs (on ne
    crédite pas un test qui échoue déjà sur le code correct).
    """
    mutants = generer_mutants(source) if mutants is None else mutants
    if not mutants:
        return ResultatMutation(mutants=[], tueurs={})
    executions = sandbox.run_mutants_in_sandbox({m.id: m.source for m in mutants}, tests)
    return ResultatMutation(
        mutants=mutants,
        tueurs={m.id: _tueurs(executions[m.id], tests_valides) for m in mutants},
    )
