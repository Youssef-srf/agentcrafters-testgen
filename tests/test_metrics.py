"""Tests de l'étape 9 : statistiques (Holm, Wilcoxon apparié), rejet du critique, ordre des unités."""

import pandas as pd
import pytest

from eval.journal import JournalCampagne
from eval.metrics import comparer, holm, ic_bootstrap, perimetre, rejet_critique
from eval.relire_traces import categorie_echec
from eval.run_campaign import unites
from testgen.tasks import Tache


def test_holm():
    assert holm([0.01, 0.04, 0.03]) == pytest.approx([0.03, 0.06, 0.06])
    assert holm([0.5]) == [0.5]


def test_wilcoxon_apparie_sur_les_taches_communes():
    pt = pd.DataFrame({"configuration": ["A"] * 4 + ["B"] * 3, "task_id": ["t1", "t2", "t3", "t4", "t1", "t2", "t3"],
                       "m": [0.5, 0.5, 0.5, 0.9, 0.6, 0.7, 0.8]})
    r = comparer(pt, "A", "B", "m")
    assert r["taches"] == 3 and r["gagne"] == 3 and r["difference"] == pytest.approx(0.2)
    egal = comparer(pd.concat([pt[pt.configuration == "A"], pt[pt.configuration == "A"].assign(configuration="C")]),
                    "A", "C", "m")
    assert egal["p"] == 1.0   # aucune différence : pas de test


def test_ic_bootstrap_encadre_la_moyenne():
    bas, haut = ic_bootstrap([0.0, 1.0] * 20)
    assert bas < 0.5 < haut


def test_rejet_critique_compte_les_grilles_insuffisantes():
    historique = [{"evenement": "filtre", "decisions": [
        {"nom": "a", "accepte": True, "motif": "accepté", "score": 6},
        {"nom": "b", "accepte": False, "motif": "grille 3/6 < 5", "score": 3},
        {"nom": "c", "accepte": False, "motif": "échoue sur le code correct", "score": None},
    ]}, {"evenement": "critique", "detail": []}]
    assert rejet_critique(historique) == (2, 1)


def test_passes_completes_l_une_apres_l_autre():
    taches = [Tache(task_id=t, source="", entry_point="f", spec="") for t in ("t1", "t2")]
    cles = unites(["A", "B", "C"], taches, 2)
    assert cles[:6] == ["A|t1|0", "B|t1|0", "C|t1|0", "A|t2|0", "B|t2|0", "C|t2|0"]
    assert cles[6:] == ["A|t1|1", "B|t1|1", "C|t1|1", "A|t2|1", "B|t2|1", "C|t2|1"]


def test_perimetre_passes_completes_et_taches_exclues(tmp_path, monkeypatch):
    monkeypatch.setattr("eval.metrics.taches_prevues", lambda partie: ["t1", "t2", "t3"])
    j = JournalCampagne(tmp_path / "c.jsonl", profil="gemma")
    for c in ("A", "B"):
        for t in ("t1", "t2", "t3"):
            if (c, t) == ("B", "t2"):
                j.marquer_non_aboutie(f"{c}|{t}|0", "504")
            else:
                j.enregistrer(f"{c}|{t}|0", {"configuration": c, "task_id": t, "repetition": 0})
    j.enregistrer("A|t1|1", {"configuration": "A", "task_id": "t1", "repetition": 1})   # passe 2 entamée
    relu = JournalCampagne(tmp_path / "c.jsonl", profil="gemma")
    assert len(relu.resultats()) == 6 and len(relu.non_abouties()) == 1
    per = perimetre(relu, "dev")
    assert per["passes"] == 1 and per["retenues"] == ["t1", "t3"] and list(per["exclues"]) == ["t2"]
    assert "B|t2|1" in per["manquantes_passe_suivante"]
    assert relu.oublier_non_abouties() == 1 and not relu.deja_fait("B|t2|0")


def test_categorie_des_echecs():
    assert categorie_echec("Failed: Timeout >5.0s") == "délai"
    assert categorie_echec("NameError: name 'math' is not defined") == "import"
    assert categorie_echec("AssertionError: assert 3 == 4") == "oracle faux"
    assert categorie_echec("TypeError: unsupported operand") == "autre"


def test_valides_meme_definition_pour_toutes_les_configurations():
    from eval.metrics import valides_3_sur_3
    historique = [{"evenement": "generateur", "tests": 5}, {"evenement": "executeur", "tests": 5, "valides": 4},
                  {"evenement": "filtre", "decisions": []}, {"evenement": "executeur", "tests": 3, "valides": 3}]
    assert valides_3_sur_3(historique) == pytest.approx(7 / 8)   # tests exécutés (réparés compris) qui passent 3/3
    assert pd.isna(valides_3_sur_3([{"tour": 1}]))   # A, B, C : pas d'exécuteur -> définition du journal


def test_bugs_par_config_compte_les_passes():
    from eval.metrics import bugs_par_config
    df = pd.DataFrame({"configuration": ["D", "D", "E"],
                       "bugs_detectes": [{"bug_01": True, "bug_02": False}, {"bug_01": True, "bug_02": True},
                                         {"bug_01": False, "bug_02": True}]})
    b = bugs_par_config(df).set_index("configuration")
    assert b.loc["D", "passes"] == 2 and b.loc["D", "bug_01"] == 1.0 and b.loc["D", "bug_02"] == 0.5
    assert b.loc["E", "bug_01"] == 0.0


def test_divergences_seulement_ou_le_superviseur_change_de_chemin():
    from eval.metrics import chemin, divergences
    tour = [{"evenement": e} for e in ("analyste", "generateur", "executeur", "critique", "filtre", "fin_de_tour")]
    sans_analyste = [{"evenement": e} for e in ("generateur", "executeur", "critique", "filtre", "fin_de_tour")]
    assert chemin([{"evenement": "plan"}] + tour) == chemin(tour)   # le plan du superviseur ne compte pas
    ligne = lambda c, t, h, m: {"configuration": c, "task_id": t, "repetition": 0, "historique": h,  # noqa: E731
                                "couverture_branches": m, "score_mutation": m, "bug_detecte": 1.0, "appels_llm": 6}
    df = pd.DataFrame([ligne("E", "t1", [{"evenement": "plan"}] + tour, 0.9), ligne("E-chaine", "t1", tour, 0.9),
                       ligne("E", "t2", sans_analyste, 0.5), ligne("E-chaine", "t2", tour, 0.8)])
    d = divergences(df)
    assert d["unites"] == 2 and d["unites_divergentes"] == 1 and d["taches_divergentes"] == ["t2"]
    assert d["ecarts"].set_index("metrique").loc["score_mutation", "difference"] == pytest.approx(0.3)
