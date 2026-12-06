"""Filtre d'acceptation (règle 5) : une décision de CODE, jamais un avis de LLM.

Un test candidat est accepté si et seulement si :
1. il passe 3 fois sur 3 sur le code correct ;
2. le Critique lui donne au moins 5/6 sur la grille (somme faite ici, par le code) ;
3. il gagne de la couverture de branches OU tue un mutant que la suite ne tuait pas.

Les candidats sont examinés du plus grand apport au plus petit ; chaque test
accepté met à jour la suite, donc deux tests qui couvrent la même nouvelle
branche ne sont pas acceptés tous les deux.
"""

from pydantic import BaseModel

from testgen import config
from testgen.agents.executeur import Apport, ExecReport, Totaux
from testgen.schemas import GeneratedTest, Rubric


class EtatSuite(BaseModel):
    """La suite acceptée et ce qu'elle couvre."""
    acceptes: list[GeneratedTest] = []
    apports: dict[str, Apport] = {}

    @property
    def lignes(self) -> set[int]:
        return set().union(*(a.lignes for a in self.apports.values()))

    @property
    def branches(self) -> set[tuple[int, int]]:
        return set().union(*(a.branches for a in self.apports.values()))

    @property
    def mutants_tues(self) -> set[str]:
        return set().union(*(a.mutants for a in self.apports.values()))

    def taux_branches(self, totaux: Totaux) -> float:
        return len(self.branches) / len(totaux.branches) if totaux.branches else (1.0 if self.acceptes else 0.0)

    def taux_mutation(self, totaux: Totaux) -> float:
        return len(self.mutants_tues) / len(totaux.mutants) if totaux.mutants else (1.0 if self.acceptes else 0.0)


class Decision(BaseModel):
    nom: str
    accepte: bool
    motif: str
    score: int | None = None
    branches_gagnees: int = 0
    mutants_gagnes: int = 0


def gain(apport: Apport, etat: EtatSuite) -> tuple[int, int]:
    """(nouvelles branches, nouveaux mutants tués) qu'apporterait ce test."""
    return len(apport.branches - etat.branches), len(apport.mutants - etat.mutants_tues)


def passe_3_sur_3(rapport: ExecReport, nom: str) -> bool:
    return rapport.statuts.get(nom) == ["passed"] * config.NB_EXECUTIONS_VALIDATION


def decider(candidats: list[GeneratedTest], rapport: ExecReport, rubriques: dict[str, Rubric],
            etat: EtatSuite) -> tuple[list[Decision], EtatSuite]:
    """Applique la règle 5 aux candidats ; renvoie les décisions et la nouvelle suite."""
    # Les tests déjà acceptés sont remesurés : on met à jour leurs mutants tués.
    nouvel_etat = EtatSuite(
        acceptes=[t for t in etat.acceptes if t.nom in rapport.apports],
        apports={n: rapport.apports[n] for n in etat.apports if n in rapport.apports},
    )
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
        nouvel_etat.acceptes.append(t)
        nouvel_etat.apports[t.nom] = rapport.apports[t.nom]
        decisions.append(Decision(nom=t.nom, accepte=True, motif="accepté", score=rubrique.score,
                                  branches_gagnees=branches, mutants_gagnes=mutants))
    return decisions, nouvel_etat
