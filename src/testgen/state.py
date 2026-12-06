"""État partagé du graphe LangGraph (configurations D et E).

Chaque nœud lit l'état et renvoie un dictionnaire des clés qu'il modifie.
`historique` utilise un réducteur (operator.add) : les entrées des nœuds
s'ajoutent au lieu de se remplacer.
"""

import operator
from typing import Annotated, TypedDict

from testgen.agents.executeur import ExecReport, Totaux
from testgen.filtre import EtatSuite
from testgen.llm import Budget
from testgen.schemas import GeneratedTest, Rubric, TestIntent
from testgen.tasks import Tache


class EtatGraphe(TypedDict, total=False):
    # Fixé au départ
    tache: Tache
    configuration: str             # "D" ou "E"
    avec_mutants: bool             # E : l'analyste voit les mutants survivants
    repetition: int
    budget: Budget
    totaux: Totaux                 # lignes, branches et mutants du module

    # Déroulement des tours
    tour: int
    plan: list[str]                # étapes du tour (superviseur) ; vide en chaîne linéaire
    position: int                  # prochaine étape du plan
    suivant: str                   # nœud vers lequel router
    resume_precedent: str          # résumé du tour précédent pour le superviseur

    # Données de travail
    intentions: list[TestIntent]           # proposées par l'analyste, pas encore traduites
    candidats: list[GeneratedTest]         # écrits par le générateur, pas encore exécutés
    a_reexecuter: list[GeneratedTest]      # corrigés par le critique, à exécuter au prochain passage
    candidats_executes: list[GeneratedTest]
    rapport: ExecReport
    rubriques: dict[str, Rubric]
    etat: EtatSuite                        # suite acceptée par le filtre (règle 5)
    tests_generes: int

    # Arrêt (règle 6)
    meilleur: tuple[float, float]          # (branches, mutation) de la meilleure suite vue
    sans_progres: int
    arret: str                             # raison d'arrêt ; vide tant que le graphe tourne

    historique: Annotated[list[dict], operator.add]
