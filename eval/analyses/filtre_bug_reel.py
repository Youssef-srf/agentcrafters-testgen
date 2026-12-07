"""Analyse 3a (synthese_finale.md, § 5 bis) : le filtre de D/E jette-t-il des tests qui auraient détecté
le vrai bug de HumanEvalPack ?

Ce que fait le script, sur la campagne test_final_gemma (périmètre test30 : passes complètes, 27 tâches) :
1. taille moyenne des suites finales par configuration (A : tous les tests livrés ; B, C : les valides ;
   D, E : les acceptés par le filtre) ;
2. pour chaque unité D, E ou E-chaîne dont la suite finale rate le bug réel, relit dans les traces la
   dernière version de chaque test refusé par le filtre (générateur, puis réparation du critique) et
   l'exécute SEUL, dans le bac à sable Docker, contre la solution buggée (`eval.verite_terrain`) ;
3. compte, par motif de refus, les tests qui échouent sur la version buggée (= auraient détecté le bug),
   et les unités où au moins un test refusé pour « aucune nouvelle branche ni nouveau mutant tué »
   l'aurait détecté ; affiche quelques exemples.

Aucun appel LLM, aucune unité relancée ; le code généré ne s'exécute que dans le conteneur (règle 1).
Évaluation seulement : lit la solution buggée, n'est importé par aucun module de src/testgen (règle 7).

Usage (Docker Desktop lancé, image du bac à sable à jour) :
    uv run python -m eval.analyses.filtre_bug_reel
Sortie : results/analyse_filtre_bug_reel.csv (une ligne par test refusé examiné).
"""

import json
from collections import defaultdict

import pandas as pd

from eval.metrics import charger
from eval.verite_terrain import source_buggee
from testgen import config, sandbox
from testgen.execution import assembler, nom_fonction
from testgen.llm import extraire_json
from testgen.schemas import GeneratedTest
from testgen.tracing import lire_traces

CAMPAGNE, PARTIE = "test_final_gemma", "test30"
MOTIF_GAIN = "aucune nouvelle branche ni nouveau mutant tué"
SORTIE = config.DOSSIER_RESULTATS / "analyse_filtre_bug_reel.csv"


def _lire_sortie(trace: dict) -> dict:
    try:
        return json.loads(trace["sortie_brute"])
    except Exception:
        return json.loads(extraire_json(trace["sortie_brute"]))


def versions(fichier: str) -> dict[str, list[GeneratedTest]]:
    """Toutes les versions de chaque test produites dans l'unité (générateur, puis réparations du critique)."""
    v = defaultdict(list)
    for t in lire_traces(fichier):
        if t.get("type") != "llm" or not t.get("valide") or t["agent"] not in ("generateur", "critique"):
            continue
        sortie = _lire_sortie(t)
        if t["agent"] == "generateur":
            for x in sortie.get("tests", []):
                v[x["nom"]].append(GeneratedTest(**x))
        elif sortie.get("test_corrige"):
            x = sortie["test_corrige"]
            v[x["nom"]].append(GeneratedTest(**x))
    return v


def main() -> None:
    df = charger(CAMPAGNE, PARTIE)
    df["taille_suite"] = df.tests.apply(len)
    print("Taille moyenne de la suite finale (moyenne par tâche) :")
    print(df.groupby(["configuration", "task_id"]).taille_suite.mean().groupby("configuration").mean().round(2).to_dict())

    manques = df[df.configuration.isin(["D", "E", "E-chaine"]) & (df.bug_detecte < 1)]
    print(f"\nUnités D/E/E-chaîne qui ratent le bug réel : {len(manques)}")
    print(manques[["configuration", "task_id", "repetition", "taille_suite"]].to_string(index=False))

    lignes, cache = [], {}
    for _, u in manques.iterrows():
        refuses = defaultdict(list)
        for e in u.historique:
            if e.get("evenement") == "filtre":
                for d in e["decisions"]:
                    refuses[d["motif"]].append(d["nom"])
        v = versions(u.fichier_trace)
        for motif, noms in refuses.items():
            if motif == "accepté":
                continue
            for nom in noms:
                base = {"config": u.configuration, "tache": u.task_id, "passe": u.repetition + 1,
                        "motif": motif, "test": nom}
                if nom not in v:
                    lignes.append({**base, "detecte": None, "message": "", "code": ""})
                    continue
                t = v[nom][-1]   # dernière version (réparée le cas échéant) : celle que le filtre a vue
                cle = u.task_id + "\0" + t.code
                if cle not in cache:
                    res = sandbox.run_in_sandbox(source_buggee(u.task_id), assembler([t]), coverage=False)
                    if res.erreur:   # la version buggée fait planter ou boucler le test : bug visible
                        cache[cle] = {"detecte": True, "message": res.erreur[-200:]}
                    else:
                        st = [x for x in res.runs[0].tests if nom_fonction(x.nom) == nom]
                        cache[cle] = {"detecte": (not st) or any(x.statut != "passed" for x in st),
                                      "message": next((x.message for x in st if x.statut != "passed"), "")[:300]}
                lignes.append({**base, **cache[cle], "code": t.code})

    r = pd.DataFrame(lignes)
    r.to_csv(SORTIE, index=False)
    print("\nTests refusés, par motif, et combien échouent sur la version buggée :")
    print(r.groupby("motif").detecte.agg(["count", "sum"]))
    g = r[r.motif == MOTIF_GAIN]
    par_unite = g.groupby(["config", "tache", "passe"]).detecte.any()
    print(f"\nUnités où au moins un test refusé pour « {MOTIF_GAIN} » aurait détecté le bug : "
          f"{int(par_unite.sum())}/{len(manques)}")
    print(par_unite.to_string())
    for _, l in g[g.detecte == True].head(3).iterrows():  # noqa: E712
        print("\n--- exemple", l.config, l.tache, "passe", l.passe, l.test)
        print(l.code)
        print("message sur la version buggée :", l.message)
    print(f"\nécrit : {SORTIE.relative_to(config.RACINE)}")


if __name__ == "__main__":
    main()
