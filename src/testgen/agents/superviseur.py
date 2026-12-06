"""Superviseur : un appel LLM par tour, qui renvoie le Plan du tour (registre fermé).

Le superviseur ne décide ni de l'acceptation des tests (règle 5, filtre.py) ni
de l'arrêt (règle 6, code du graphe) : il choisit seulement l'enchaînement des
agents pendant le tour.
"""

from testgen import config, prompts
from testgen.llm import Budget, appeler_structure
from testgen.schemas import Plan
from testgen.tasks import Tache


def planifier(tache: Tache, *, tour: int, nb_acceptes: int, branches: float, mutation: float, sans_progres: int,
              nb_a_reexecuter: int, nb_intentions: int, avec_mutants: bool, resume_precedent: str,
              budget: Budget, repetition: int) -> Plan:
    prompt = prompts.charger(
        "superviseur", entry_point=tache.entry_point, tour=tour, max_tours=config.MAX_TOURS,
        mutants_dispo=", mutants survivants" if avec_mutants else "",
        nb_acceptes=nb_acceptes, branches=f"{branches:.0%}", mutation=f"{mutation:.0%}",
        objectif_branches=f"{config.OBJECTIF_BRANCHES:.0%}", objectif_mutants=f"{config.OBJECTIF_MUTANTS:.0%}",
        sans_progres=sans_progres, nb_a_reexecuter=nb_a_reexecuter, nb_intentions=nb_intentions,
        budget_restant=budget.restants, resume_precedent=resume_precedent or "aucun (premier tour)",
    )
    return appeler_structure("superviseur", prompt, Plan, temperature=0.0, budget=budget, repetition=repetition)
