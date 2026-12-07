"""Analyse 3b (synthese_finale.md, § 6 bis) : sur la cible FastAPI, où passent les 12 appels de D, E et
E-chaîne, et pourquoi bug_03 et bug_04 ne sont jamais détectés.

Ce que fait le script, sur la campagne cible_final_gemma (unités terminées de D, E, E-chaîne) :
1. compte les appels LLM par agent en relisant les traces, en séparant le critique en « grille »
   (Rubric) et « réparation » (Repair), et les sorties refusées par pydantic (elles comptent dans le budget) ;
2. affiche les intentions produites par l'Analyste ;
3. pour chaque test généré (dernière version, acceptée ou refusée), l'exécute dans le bac à sable Docker
   contre les versions bug_03 et bug_04 du service (`eval.cible`), et indique ses routes HTTP, s'il utilise
   le paramètre `decalage` (pagination, bug_04) et la route de retour (bug_03), et la décision du filtre.

Aucun appel LLM, aucune unité relancée ; le code généré ne s'exécute que dans le conteneur (règle 1).
Évaluation seulement : lit les patchs des bugs, n'est importé par aucun module de src/testgen (règle 7).

Usage (Docker Desktop lancé, image du bac à sable à jour) :
    uv run python -m eval.analyses.cible_budget_bugs
Sortie : affichage seulement.
"""

import json
import re
from collections import Counter, defaultdict

from eval.cible import bug_detecte, versions_buggees
from eval.journal import JournalCampagne
from testgen import config
from testgen.execution import assembler
from testgen.llm import extraire_json
from testgen.schemas import GeneratedTest
from testgen.tracing import lire_traces

CAMPAGNE = "cible_final_gemma"
BUGS = ("bug_03", "bug_04")


def _lire_sortie(trace: dict) -> dict:
    try:
        return json.loads(trace["sortie_brute"])
    except Exception:
        return json.loads(extraire_json(trace["sortie_brute"]))


def main() -> None:
    journal = JournalCampagne(config.DOSSIER_RESULTATS / "campagnes" / f"{CAMPAGNE}.jsonl", profil="gemma")
    unites = [u for u in journal.resultats() if u["configuration"] in ("D", "E", "E-chaine")]
    bugs = versions_buggees()
    cache: dict[tuple[str, str], bool] = {}

    def detecte(test: GeneratedTest, bug: str) -> bool:
        if (test.code, bug) not in cache:
            cache[(test.code, bug)] = bug_detecte(bugs[bug], assembler([test]), {test.nom})
        return cache[(test.code, bug)]

    print("=== Appels par agent (critique séparé en grille / réparation)")
    for u in sorted(unites, key=lambda u: (u["configuration"], u["repetition"])):
        appels = Counter()
        versions = defaultdict(list)
        intentions = []
        for t in lire_traces(u["fichier_trace"]):
            if t.get("type") != "llm":
                continue
            agent = t["agent"]
            if agent == "critique":
                agent = "critique (réparation)" if '"diagnostic"' in (t.get("sortie_brute") or "") else "critique (grille)"
            appels[agent + ("" if t.get("valide") else " [sortie refusée]")] += 1
            if not t.get("valide"):
                continue
            s = _lire_sortie(t)
            if t["agent"] == "generateur":
                for x in s.get("tests", []):
                    versions[x["nom"]].append(GeneratedTest(**x))
            elif t["agent"] == "critique" and s.get("test_corrige"):
                versions[s["test_corrige"]["nom"]].append(GeneratedTest(**s["test_corrige"]))
            elif t["agent"] == "analyste":
                intentions += [i.get("comportement", "")[:90] for i in s.get("intentions", [])]
        decision = {d["nom"]: d["motif"] for e in u["historique"] if e.get("evenement") == "filtre"
                    for d in e["decisions"]}
        print(f"\n{u['configuration']} passe {u['repetition'] + 1} : arrêt={u['arret']}, appels={u['appels_llm']}, "
              f"par agent (journal) {u['appels_par_agent']}")
        print("   traces :", dict(appels))
        print("   intentions de l'analyste :", intentions)
        for nom, vs in versions.items():
            t = vs[-1]
            routes = sorted(set(re.findall(r'client\.(get|post|put|delete|patch)\(\s*f?["\']([^"\'?{]+)', t.code)))
            etat = "ACCEPTÉ" if decision.get(nom) == "accepté" else "refusé "
            detail = " ".join(f"{b}={detecte(t, b)!s:5}" for b in BUGS)
            print(f"   {etat} {nom:55s} {detail} decalage={'decalage' in t.code} retour={'/retour' in t.code} "
                  f"motif={decision.get(nom, '?')} routes={routes}")


if __name__ == "__main__":
    main()
