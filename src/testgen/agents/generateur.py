"""Générateur-Tests : un GeneratedTest par intention de l'Analyste."""

from testgen import prompts
from testgen.agents.analyste import decrire_lacunes
from testgen.agents.executeur import Totaux
from testgen.configurations import decrire_valides, numeroter, renommer_collisions
from testgen.filtre import EtatSuite
from testgen.llm import Budget, appeler_structure
from testgen.schemas import GeneratedTest, SuiteGeneree, TestIntent
from testgen.tasks import Tache

MAX_TESTS_SANS_INTENTION = 5


def decrire_intentions(intentions: list[TestIntent]) -> str:
    return "\n".join(
        f"{i}. [{it.cible}] {it.comportement}\n   entrée : {it.entree}\n   attendu : {it.attendu}"
        for i, it in enumerate(intentions, 1)
    )


def generer(tache: Tache, intentions: list[TestIntent], totaux: Totaux, etat: EtatSuite, tour: int,
            budget: Budget, repetition: int) -> list[GeneratedTest]:
    """Sans intention (le superviseur a sauté l'analyste), le générateur vise directement les lacunes."""
    if intentions:
        texte, maximum = decrire_intentions(intentions), len(intentions)
    else:
        texte = "Aucune intention fournie : écris des tests pour combler ces lacunes.\n" + \
                decrire_lacunes(tache.source, totaux, etat)
        maximum = MAX_TESTS_SANS_INTENTION
    prompt = prompts.charger(
        "generateur_intentions", mode=tache.mode, entry_point=tache.entry_point, spec=tache.spec.strip(),
        source_numerote=numeroter(tache.source), tests_acceptes=decrire_valides(etat.acceptes),
        intentions=texte, max_tests=maximum,
    )
    suite = appeler_structure("generateur", prompt, SuiteGeneree, systeme=prompts.charger("generateur_systeme", mode=tache.mode),
                              temperature=0.2, budget=budget, repetition=repetition)
    return renommer_collisions(suite.tests[:maximum], {t.nom for t in etat.acceptes}, tour)
