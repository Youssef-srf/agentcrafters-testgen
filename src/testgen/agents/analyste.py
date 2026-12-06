"""Analyste-Couverture : outil (lacunes calculées par le code) + LLM (intentions de test).

Configuration D : il ne voit que les lignes et branches manquantes.
Configuration E : il voit EN PLUS les mutants survivants (seule différence D / E).
"""

from testgen import prompts
from testgen.agents.executeur import Totaux
from testgen.configurations import decrire_valides, numeroter
from testgen.filtre import EtatSuite
from testgen.llm import Budget, appeler_structure
from testgen.schemas import ListeIntentions
from testgen.tasks import Tache

MAX_INTENTIONS = 5
MAX_MUTANTS_MONTRES = 6


def decrire_lacunes(source: str, totaux: Totaux, etat: EtatSuite) -> str:
    lignes = source.splitlines()
    texte = lambda n: lignes[n - 1].strip() if 0 < n <= len(lignes) else ""  # noqa: E731
    manquantes = sorted(totaux.lignes - etat.lignes)
    branches = sorted(totaux.branches - etat.branches)
    morceaux = [f"Lignes couvertes : {len(totaux.lignes) - len(manquantes)}/{len(totaux.lignes)} ; "
                f"branches : {len(totaux.branches) - len(branches)}/{len(totaux.branches)}."]
    if manquantes:
        morceaux.append("Lignes jamais exécutées :")
        morceaux += [f"  ligne {n} : `{texte(n)}`" for n in manquantes]
    if branches:
        morceaux.append("Branches jamais prises :")
        for depart, arrivee in branches:
            cible = f"ligne {arrivee} (`{texte(arrivee)}`)" if arrivee > 0 else "sortie de la fonction"
            morceaux.append(f"  ligne {depart} (`{texte(depart)}`) -> {cible}")
    if not manquantes and not branches:
        morceaux.append("Toutes les lignes et branches sont couvertes : vise les cas limites et les mutants.")
    return "\n".join(morceaux)


def decrire_mutants(totaux: Totaux, etat: EtatSuite) -> str:
    survivants = [m for m in totaux.mutants if m.id not in etat.mutants_tues]
    if not survivants:
        return "\n## Mutants survivants\nAucun : tous les mutants sont tués.\n"
    lignes = [f"- {m.id} : {m.description}" for m in survivants[:MAX_MUTANTS_MONTRES]]
    reste = len(survivants) - MAX_MUTANTS_MONTRES
    return (
        f"\n## Mutants survivants ({len(survivants)} sur {len(totaux.mutants)})\n"
        "Chaque mutant est une copie du code avec UNE modification ; aucun test accepté ne le distingue du code.\n"
        "Pour tuer un mutant, propose une entrée pour laquelle le code et le mutant donnent des résultats "
        "différents. Certains mutants sont équivalents (aucune entrée ne les distingue) : ignore-les.\n"
        + "\n".join(lignes) + (f"\n(et {reste} autres)" if reste > 0 else "") + "\n"
    )


def analyser(tache: Tache, totaux: Totaux, etat: EtatSuite, avec_mutants: bool, budget: Budget,
             repetition: int) -> ListeIntentions:
    prompt = prompts.charger(
        "analyste", mode=tache.mode, entry_point=tache.entry_point, spec=tache.spec.strip(), source_numerote=numeroter(tache.source),
        tests_acceptes=decrire_valides(etat.acceptes), lacunes=decrire_lacunes(tache.source, totaux, etat),
        section_mutants=decrire_mutants(totaux, etat) if avec_mutants else "", max_intentions=MAX_INTENTIONS,
    )
    return appeler_structure("analyste", prompt, ListeIntentions, temperature=0.2, budget=budget,
                             repetition=repetition)
