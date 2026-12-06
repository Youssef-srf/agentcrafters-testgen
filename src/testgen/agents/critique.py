"""Critique-Pertinence : un test à la fois.

- Test qui passe 3/3 et qui apporterait quelque chose -> Rubric (6 booléens).
- Test qui échoue -> Repair (corriger ou abandonner).
Pour économiser le budget (12 appels par tâche), le CODE choisit quels tests
méritent un appel : les tests valides sans aucun apport potentiel sont rejetés
sans être jugés, et le nombre d'appels par tour est plafonné.
"""

from testgen import prompts
from testgen.agents.executeur import ExecReport
from testgen.configurations import decrire_valides, numeroter
from testgen.filtre import EtatSuite, gain, passe_3_sur_3
from testgen.llm import Budget, BudgetEpuise, appeler_structure
from testgen.schemas import GeneratedTest, Repair, Rubric
from testgen.tasks import Tache

MAX_JUGEMENTS_PAR_TOUR = 4
MAX_REPARATIONS_PAR_TOUR = 2


def juger(tache: Tache, test: GeneratedTest, etat: EtatSuite, budget: Budget, repetition: int) -> Rubric:
    prompt = prompts.charger(
        "critique_grille", mode=tache.mode, entry_point=tache.entry_point, spec=tache.spec.strip(),
        source_numerote=numeroter(tache.source), tests_acceptes=decrire_valides(etat.acceptes),
        code_test=test.code.strip(),
    )
    return appeler_structure("critique", prompt, Rubric, temperature=0.0, budget=budget, repetition=repetition)


def reparer(tache: Tache, test: GeneratedTest, erreur: str, budget: Budget, repetition: int) -> Repair:
    prompt = prompts.charger(
        "critique_reparation", mode=tache.mode, entry_point=tache.entry_point, spec=tache.spec.strip(),
        source_numerote=numeroter(tache.source), code_test=test.code.strip(),
        erreur=erreur.strip()[:1500] or "échec sans message", nom=test.nom,
    )
    repair = appeler_structure("critique", prompt, Repair, temperature=0.2, budget=budget, repetition=repetition)
    if repair.test_corrige is not None and repair.test_corrige.nom != test.nom:
        # garder le nom d'origine : la correction remplace le test en échec
        code = repair.test_corrige.code.replace(f"def {repair.test_corrige.nom}(", f"def {test.nom}(", 1)
        repair.test_corrige = GeneratedTest(nom=test.nom, intention=repair.test_corrige.intention, code=code)
    return repair


def critiquer(tache: Tache, candidats: list[GeneratedTest], rapport: ExecReport, etat: EtatSuite,
              budget: Budget, repetition: int) -> tuple[dict[str, Rubric], list[GeneratedTest], list[dict]]:
    """Renvoie (grilles des tests jugés, tests corrigés à réexécuter, journal des décisions du critique)."""
    rubriques: dict[str, Rubric] = {}
    corriges: list[GeneratedTest] = []
    journal: list[dict] = []

    a_juger = [t for t in candidats if passe_3_sur_3(rapport, t.nom) and t.nom in rapport.apports
               and any(gain(rapport.apports[t.nom], etat))]
    a_juger.sort(key=lambda t: gain(rapport.apports[t.nom], etat), reverse=True)
    en_echec = [t for t in candidats if not passe_3_sur_3(rapport, t.nom)]
    try:
        for t in a_juger[:MAX_JUGEMENTS_PAR_TOUR]:
            rubriques[t.nom] = juger(tache, t, etat, budget, repetition)
            journal.append({"test": t.nom, "grille": rubriques[t.nom].score})
        for t in en_echec[:MAX_REPARATIONS_PAR_TOUR]:
            r = reparer(tache, t, rapport.messages.get(t.nom, ""), budget, repetition)
            journal.append({"test": t.nom, "reparation": r.decision})
            if r.test_corrige is not None:
                corriges.append(r.test_corrige)
    except BudgetEpuise:
        journal.append({"budget": "épuisé pendant la critique"})
    return rubriques, corriges, journal
