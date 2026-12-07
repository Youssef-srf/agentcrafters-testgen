"""Métriques de l'étape 9 : synthèse par configuration, Wilcoxon apparié, rejet du critique, coût.

Usage : uv run python -m eval.metrics --campagne test_final_gemma --partie test

Périmètre (règle de la campagne finale) : seules les passes COMPLÈTES comptent (chaque unité de la passe
est terminée ou marquée non aboutie), et seules les tâches terminées par TOUTES les configurations dans
toutes ces passes ; les tâches exclues sont affichées avec leur raison.
Unité statistique = la TÂCHE : les répétitions d'une (configuration, tâche) sont d'abord moyennées,
puis les configurations sont comparées sur les tâches qu'elles ont TOUTES DEUX terminées (appariement).
Test : Wilcoxon signé apparié (scipy, bilatéral), correction de Holm sur les comparaisons d'une même
métrique. Intervalles : bootstrap à 95 % sur les tâches (graine 42).
Référence : les tests d'origine de HumanEvalPack (results/verification_<partie>.csv et
results/mutation_origine_<partie>.csv), comparés eux aussi tâche par tâche.

« Tests valides » a la même définition pour toutes les configurations : part des tests exécutés qui
passent 3 fois sur 3 sur le code correct. Pour D et E, la part des tests générés que le filtre accepte
(suite finale) est une colonne à part, « acceptés par le filtre » (`taux_acceptes`).

Mode descriptif (`--descriptif`, prévu pour la cible : une seule tâche) : moyenne sur les passes
terminées de chaque configuration (une unité non aboutie n'exclut pas la tâche), détail par bug injecté,
aucun test statistique.

Sorties : results/<campagne>_synthese.csv, results/<campagne>_wilcoxon.csv (et <campagne>_bugs.csv
en mode descriptif).
"""

import numpy as np
import pandas as pd
import typer
from rich.console import Console
from rich.table import Table
from scipy.stats import wilcoxon

from eval.incidents import incidents_campagne
from eval.journal import JournalCampagne
from testgen import config
from testgen.tasks import CIBLES, lire_split

console = Console()

ORDRE = ["A", "B", "C", "D", "E", "E-chaine"]
ORIGINE = "origine"
QUALITE = ["taux_valides", "taux_acceptes", "suite_verte", "couverture_lignes", "couverture_branches", "score_mutation", "bug_detecte"]
COUT = ["appels_llm", "jetons_entree", "jetons_sortie", "duree_s"]
NOMS = {"taux_valides": "tests valides", "taux_acceptes": "acceptés par le filtre", "suite_verte": "suite verte", "couverture_lignes": "lignes",
        "couverture_branches": "branches", "score_mutation": "mutation", "bug_detecte": "bug détecté",
        "rejet_critique": "rejet critique", "appels_llm": "appels LLM", "jetons_entree": "jetons entrée",
        "jetons_sortie": "jetons sortie", "duree_s": "durée (s)"}
# Ablation : chaque configuration ajoute une seule brique à la précédente ; topologie : même budget.
ABLATION = [("A", "B"), ("B", "C"), ("C", "D"), ("D", "E")]
TOPOLOGIE = [("E", "E-chaine")]


# --- Chargement ---------------------------------------------------------------------------------
def rejet_critique(historique: list[dict]) -> tuple[int, int]:
    """(tests jugés par le critique, tests rejetés par la grille) d'après les décisions du filtre."""
    juges = rejetes = 0
    for e in historique or []:
        for d in e.get("decisions", []) if e.get("evenement") == "filtre" else []:
            if d.get("score") is not None or d["motif"].startswith("grille"):
                juges += 1
                rejetes += d["motif"].startswith("grille")
    return juges, rejetes


def valides_3_sur_3(historique: list[dict]) -> float:
    """D et E : part des tests exécutés (générés ou réparés) qui passent 3/3 sur le code correct,
    d'après les événements `executeur` de l'historique ; NaN pour A, B, C (pas d'exécuteur)."""
    executes = [e for e in historique or [] if e.get("evenement") == "executeur"]
    total = sum(e.get("tests", 0) for e in executes)
    return sum(e.get("valides", 0) for e in executes) / total if total else float("nan")


def taches_prevues(partie: str) -> list[str]:
    if partie == "cible":
        return list(CIBLES)
    return lire_split()[partie]


def perimetre(journal: JournalCampagne, partie: str) -> dict:
    """Passes complètes, tâches retenues et tâches exclues (avec raison)."""
    lignes = {l["cle"]: l for l in journal.resultats() + journal.non_abouties()}
    configs = [c for c in ORDRE if any(k.startswith(c + "|") for k in lignes)]
    taches = taches_prevues(partie)
    passes = 0
    while all(f"{c}|{t}|{passes}" in lignes for c in configs for t in taches):
        passes += 1
    exclues: dict[str, str] = {}
    for t in taches:
        for p in range(passes):
            for c in configs:
                l = lignes[f"{c}|{t}|{p}"]
                if l.get("non_aboutie"):
                    exclues.setdefault(t, f"{c} passe {p + 1} non aboutie : {l.get('raison', '')[:80]}")
    suivante = [f"{c}|{t}|{passes}" for c in configs for t in taches]
    commencee = any(k in lignes for k in suivante)   # passe suivante entamée (sinon rien à signaler)
    manquantes = sorted(k for k in suivante if k not in lignes) if commencee or passes == 0 else []
    return {"configs": configs, "passes": passes, "retenues": [t for t in taches if t not in exclues],
            "exclues": exclues, "manquantes_passe_suivante": manquantes}


def charger(campagne: str, partie: str | None = None, descriptif: bool = False) -> pd.DataFrame:
    """Une ligne par unité terminée ; avec `partie`, restreinte au périmètre (df.attrs["perimetre"]).
    En mode descriptif, toutes les unités terminées des passes complètes sont gardées (aucune exclusion)."""
    journal = JournalCampagne(config.DOSSIER_RESULTATS / "campagnes" / f"{campagne}.jsonl")
    df = pd.DataFrame(journal.resultats())
    if df.empty:
        return df
    if partie is not None:
        per = perimetre(journal, partie)
        if per["passes"] == 0:
            raise SystemExit(f"{campagne} : aucune passe complète ; unités manquantes de la passe 1 : "
                             f"{per['manquantes_passe_suivante'][:20]}")
        garder = df.repetition < per["passes"]
        if not descriptif:
            garder &= df.task_id.isin(per["retenues"])
        df = df[garder].copy()
        df.attrs["perimetre"] = per
    if df.empty:
        return df
    critique = df.historique.apply(rejet_critique)
    df["juges_critique"] = critique.str[0]
    df["rejetes_critique"] = critique.str[1]
    df["suite_verte"] = df.suite_verte.astype(float)
    df["bug_detecte"] = df.bug_detecte.astype(float)
    # Même définition de « valide » pour toutes les configurations (3/3 sur le code correct) :
    # pour D et E, `valides` du journal est la suite ACCEPTÉE par le filtre -> colonne séparée.
    graphe = df.historique.apply(lambda h: any(e.get("evenement") == "executeur" for e in h or []))
    df["taux_acceptes"] = df.taux_valides.where(graphe)
    df.loc[graphe, "taux_valides"] = df.loc[graphe, "historique"].apply(valides_3_sur_3)
    if partie is not None:
        df.attrs["perimetre"] = per
    return df


def par_tache(df: pd.DataFrame) -> pd.DataFrame:
    """Moyenne des répétitions : une ligne par (configuration, tâche)."""
    colonnes = QUALITE + COUT + ["juges_critique", "rejetes_critique"]
    out = df.groupby(["configuration", "task_id"])[colonnes].mean()
    out["repetitions"] = df.groupby(["configuration", "task_id"]).size()
    return out.reset_index()


def origine_par_tache(partie: str) -> pd.DataFrame | None:
    """Les tests d'origine, mis au format de par_tache (configuration = « origine »)."""
    fichier = "test" if partie == "test30" else partie   # test30 : sous-ensemble des 60 tâches de test
    try:
        verif = pd.read_csv(config.DOSSIER_RESULTATS / f"verification_{fichier}.csv")
        mut = pd.read_csv(config.DOSSIER_RESULTATS / f"mutation_origine_{fichier}.csv")
    except FileNotFoundError:
        return None
    if "bug" in verif:   # cible d'intégration : une ligne par bug injecté -> part des bugs détectés
        verif = verif.groupby("task_id").agg(
            passe_sur_correct=("passe_sur_correct", "all"), couverture_lignes=("couverture_lignes", "mean"),
            couverture_branches=("couverture_branches", "mean"), echoue_sur_buggee=("echoue_sur_buggee", "mean"),
        ).reset_index()
    df = verif.merge(mut[["task_id", "score"]], on="task_id", how="left")
    return pd.DataFrame({
        "configuration": ORIGINE, "task_id": df.task_id, "taux_valides": df.passe_sur_correct.astype(float),
        "suite_verte": df.passe_sur_correct.astype(float), "couverture_lignes": df.couverture_lignes,
        "couverture_branches": df.couverture_branches, "score_mutation": df.score,
        "bug_detecte": df.passe_sur_correct.astype(float) * df.echoue_sur_buggee.astype(float),
    })


# --- Statistiques ----------------------------------------------------------------------------------
def ic_bootstrap(valeurs: np.ndarray, n: int = 2000, graine: int = 42) -> tuple[float, float]:
    """Intervalle de confiance à 95 % de la moyenne (bootstrap percentile sur les tâches)."""
    valeurs = np.asarray(valeurs, dtype=float)
    valeurs = valeurs[~np.isnan(valeurs)]
    if len(valeurs) < 2:
        return (float("nan"), float("nan"))
    tirages = np.random.default_rng(graine).choice(valeurs, size=(n, len(valeurs)), replace=True).mean(axis=1)
    return float(np.percentile(tirages, 2.5)), float(np.percentile(tirages, 97.5))


def synthese(pt: pd.DataFrame, configs: list[str]) -> pd.DataFrame:
    """Moyenne sur les tâches (et IC à 95 %) de chaque métrique, par configuration."""
    lignes = []
    for c in configs:
        d = pt[pt.configuration == c]
        if d.empty:
            continue
        ligne = {"configuration": c, "taches": len(d)}
        for m in QUALITE + [x for x in COUT if x in d]:
            ligne[m] = d[m].mean()
            ligne[f"{m}_bas"], ligne[f"{m}_haut"] = ic_bootstrap(d[m].to_numpy())
        if "juges_critique" in d and d.juges_critique.sum() > 0:
            ligne["rejet_critique"] = d.rejetes_critique.sum() / d.juges_critique.sum()
        lignes.append(ligne)
    return pd.DataFrame(lignes)


def holm(p: list[float]) -> list[float]:
    """Correction de Holm-Bonferroni (p ajustées, monotones)."""
    ordre = np.argsort(p)
    ajustees, courant = [0.0] * len(p), 0.0
    for rang, i in enumerate(ordre):
        courant = max(courant, min(1.0, (len(p) - rang) * p[i]))
        ajustees[i] = courant
    return ajustees


def comparer(pt: pd.DataFrame, a: str, b: str, metrique: str) -> dict:
    """Wilcoxon signé apparié de b contre a, sur les tâches terminées par les deux."""
    x = pt[pt.configuration == a].set_index("task_id")[metrique]
    y = pt[pt.configuration == b].set_index("task_id")[metrique]
    communes = x.index.intersection(y.index)
    diff = (y[communes] - x[communes]).dropna()
    res = {"a": a, "b": b, "metrique": metrique, "taches": len(diff), "moyenne_a": x[communes].mean(),
           "moyenne_b": y[communes].mean(), "difference": diff.mean(),
           "gagne": int((diff > 0).sum()), "perd": int((diff < 0).sum()), "egal": int((diff == 0).sum())}
    if (diff != 0).sum() == 0:
        res.update(statistique=float("nan"), p=1.0)   # aucune différence : rien à tester
    else:
        stat, p = wilcoxon(diff, zero_method="wilcox", alternative="two-sided")
        res.update(statistique=float(stat), p=float(p))
    return res


# --- Topologies : où le superviseur s'écarte-t-il de la chaîne ? -----------------------------------
ETAPES = {"analyste", "generateur", "executeur", "critique", "filtre", "fin_de_tour"}


def chemin(historique: list[dict]) -> tuple[str, ...]:
    """Suite des étapes exécutées (sans les appels au plan du superviseur, absents de la chaîne)."""
    return tuple(e["evenement"] for e in historique or [] if e.get("evenement") in ETAPES)


def divergences(df: pd.DataFrame, a: str = "E", b: str = "E-chaine") -> dict:
    """E et E-chaîne partagent le cache (tirages communs) : leurs résultats ne peuvent différer que
    là où le superviseur choisit un autre chemin que la chaîne. Compte ces unités (tâche, passe) et,
    sur elles SEULEMENT, mesure l'écart b - a."""
    x = df[df.configuration == a].set_index(["task_id", "repetition"])
    y = df[df.configuration == b].set_index(["task_id", "repetition"])
    communes = x.index.intersection(y.index)
    if communes.empty:
        return {}
    differents = [k for k in communes if chemin(x.loc[k, "historique"]) != chemin(y.loc[k, "historique"])]
    res = {"unites": len(communes), "unites_divergentes": len(differents),
           "taches": len({k[0] for k in communes}), "taches_divergentes": sorted({k[0] for k in differents})}
    if differents:
        lignes = []
        for m in ["couverture_branches", "score_mutation", "bug_detecte", "appels_llm"]:
            xa, yb = x.loc[differents, m].astype(float), y.loc[differents, m].astype(float)
            diff = yb - xa
            p = wilcoxon(diff).pvalue if (diff != 0).sum() > 0 else 1.0
            lignes.append({"metrique": m, "moyenne_a": xa.mean(), "moyenne_b": yb.mean(), "difference": diff.mean(),
                           "gagne": int((diff > 0).sum()), "perd": int((diff < 0).sum()), "p": float(p)})
        res["ecarts"] = pd.DataFrame(lignes)
    return res


def tests_wilcoxon(pt: pd.DataFrame, paires: list[tuple[str, str]], metriques: list[str]) -> pd.DataFrame:
    presentes = set(pt.configuration)
    lignes = [comparer(pt, a, b, m) for m in metriques for a, b in paires if a in presentes and b in presentes]
    df = pd.DataFrame(lignes)
    if df.empty:
        return df
    df["p_holm"] = df.groupby("metrique").p.transform(lambda s: holm(s.tolist()))
    return df


def bugs_par_config(df: pd.DataFrame) -> pd.DataFrame:
    """Cible : pour chaque configuration et chaque bug injecté, part des passes où la suite verte le détecte."""
    lignes = []
    for c in [c for c in ORDRE if c in set(df.configuration)]:
        d = df[df.configuration == c]
        bugs = sorted({b for x in d.bugs_detectes if isinstance(x, dict) for b in x})
        ligne = {"configuration": c, "passes": len(d)}
        for b in bugs:
            ligne[b] = sum(bool(x.get(b)) for x in d.bugs_detectes if isinstance(x, dict)) / len(d)
        lignes.append(ligne)
    return pd.DataFrame(lignes)


def tout_calculer(campagne: str, partie: str, descriptif: bool = False) -> dict:
    journal_existe = (config.DOSSIER_RESULTATS / "campagnes" / f"{campagne}.jsonl").exists()
    df = charger(campagne, partie, descriptif)
    if df.empty:
        if journal_existe:
            raise SystemExit(f"{campagne} : aucune tâche terminée par toutes les configurations (voir les non "
                             "abouties) ; pour une seule tâche (cible), utiliser --descriptif")
        raise SystemExit(f"campagne {campagne} vide ou introuvable")
    per = df.attrs["perimetre"]
    pt = par_tache(df)
    configs = [c for c in ORDRE if c in set(pt.configuration)]
    taches = sorted(set(pt.task_id))
    origine = origine_par_tache(partie)
    if origine is not None:
        origine = origine[origine.task_id.isin(taches)]   # mêmes tâches que les configurations
    pt_ref = pd.concat([pt, origine]) if origine is not None else pt
    syn = synthese(pt_ref, configs + ([ORIGINE] if origine is not None else []))
    if descriptif:   # une seule tâche : pas de test statistique
        return {"unites": df, "par_tache": pt, "synthese": syn, "wilcoxon": pd.DataFrame(), "configs": configs,
                "incidents": _incidents(campagne), "perimetre": per, "divergences": {},
                "bugs": bugs_par_config(df), "passes_par_config": df.groupby("configuration").size().to_dict()}
    paires = ABLATION + TOPOLOGIE + [(ORIGINE, c) for c in configs if origine is not None]
    wil = tests_wilcoxon(pt_ref, paires, ["couverture_branches", "score_mutation", "bug_detecte", "taux_valides"])
    cout = tests_wilcoxon(pt, ABLATION + TOPOLOGIE, ["appels_llm", "jetons_entree"])
    return {"unites": df, "par_tache": pt, "synthese": syn, "wilcoxon": pd.concat([wil, cout]),
            "configs": configs, "incidents": _incidents(campagne), "perimetre": per, "divergences": divergences(df)}


def _incidents(campagne: str) -> pd.DataFrame:
    try:
        return incidents_campagne(campagne)
    except Exception:   # traces absentes : les incidents ne sont qu'un complément
        return pd.DataFrame()


# --- Affichage ---------------------------------------------------------------------------------
def main(campagne: str = "dev_ABC_gemma", partie: str = "dev",
         descriptif: bool = typer.Option(False, help="cible : moyenne des passes terminées, sans test statistique")) -> None:
    r = tout_calculer(campagne, partie, descriptif)
    syn, wil, per = r["synthese"], r["wilcoxon"], r["perimetre"]
    if descriptif:
        console.print(f"Mode descriptif : {per['passes']} passe(s) complète(s) ; passes terminées par configuration : "
                      + ", ".join(f"{c} {n}" for c, n in r["passes_par_config"].items()))
        for t, raison in per["exclues"].items():
            console.print(f"  [yellow]non aboutie (gardée, sans cette passe)[/yellow] {t} : {raison}")
    else:
        console.print(f"Périmètre : {per['passes']} passe(s) complète(s), {len(per['retenues'])} tâche(s) retenue(s) "
                      f"sur {len(per['retenues']) + len(per['exclues'])}, configurations {', '.join(per['configs'])}")
        for t, raison in per["exclues"].items():
            console.print(f"  [yellow]exclue[/yellow] {t} : {raison}")
    if per["manquantes_passe_suivante"]:
        console.print(f"  passe {per['passes'] + 1} en cours : {len(per['manquantes_passe_suivante'])} unité(s) manquante(s) (non utilisée)")
    syn.to_csv(config.DOSSIER_RESULTATS / f"{campagne}_synthese.csv", index=False)
    if not descriptif:
        wil.to_csv(config.DOSSIER_RESULTATS / f"{campagne}_wilcoxon.csv", index=False)

    pct = lambda x: f"{x:.1%}" if pd.notna(x) else "-"  # noqa: E731
    table = Table(title=f"{campagne} — moyenne des passes terminées (descriptif, sans IC)" if descriptif else
                  f"{campagne} — moyenne sur les tâches retenues (passes moyennées), IC 95 % bootstrap")
    for e in ["config", "tâches", "valides 3/3", "acceptés", "verte", "lignes", "branches", "mutation", "bug détecté",
              "rejet critique", "appels", "jetons in"]:
        table.add_column(e, justify="right")
    for l in syn.itertuples():
        table.add_row(l.configuration, str(l.taches), pct(l.taux_valides), pct(l.taux_acceptes), pct(l.suite_verte),
                      pct(l.couverture_lignes), pct(l.couverture_branches),
                      f"{pct(l.score_mutation)} [{pct(l.score_mutation_bas)}-{pct(l.score_mutation_haut)}]",
                      pct(l.bug_detecte), pct(getattr(l, "rejet_critique", float("nan"))),
                      f"{getattr(l, 'appels_llm', float('nan')):.1f}", f"{getattr(l, 'jetons_entree', float('nan')):.0f}")
    console.print(table)

    if descriptif:
        bugs = r["bugs"]
        bugs.to_csv(config.DOSSIER_RESULTATS / f"{campagne}_bugs.csv", index=False)
        t = Table(title="Bugs détectés (part des passes où la suite verte fait échouer la version boguée)")
        for e in bugs.columns:
            t.add_column(e, justify="right")
        for l in bugs.itertuples(index=False):
            t.add_row(*[pct(v) if isinstance(v, float) else str(v) for v in l])
        console.print(t)
        console.print(f"écrit : results/{campagne}_synthese.csv, results/{campagne}_bugs.csv (aucun test statistique)")
        return

    if len(per["retenues"]) < 6:
        console.print(f"[yellow]{len(per['retenues'])} tâche(s) : le Wilcoxon apparié ne peut pas conclure (il faut au "
                      "moins 6 tâches pour p < 0,05) ; résultats descriptifs (moyenne des passes).[/yellow]")
    t = Table(title="Wilcoxon signé apparié (b contre a), p corrigée par Holm par métrique")
    for e in ["a", "b", "métrique", "tâches", "moy. a", "moy. b", "+/-/=", "p", "p Holm"]:
        t.add_column(e, justify="right")
    for l in wil.itertuples():
        t.add_row(l.a, l.b, NOMS.get(l.metrique, l.metrique), str(l.taches), f"{l.moyenne_a:.3f}",
                  f"{l.moyenne_b:.3f}", f"{l.gagne}/{l.perd}/{l.egal}", f"{l.p:.3g}",
                  f"[bold]{l.p_holm:.3g}[/bold]" if l.p_holm < 0.05 else f"{l.p_holm:.3g}")
    console.print(t)

    dv = r["divergences"]
    if dv:
        console.print(f"Topologies (cache partagé, tirages communs) : le superviseur s'écarte de la chaîne sur "
                      f"{dv['unites_divergentes']}/{dv['unites']} unités (tâche x passe), "
                      f"{len(dv['taches_divergentes'])}/{dv['taches']} tâches : {', '.join(dv['taches_divergentes']) or '-'}")
        if "ecarts" in dv:
            for l in dv["ecarts"].itertuples():
                console.print(f"  sur ces unités, {NOMS[l.metrique]} : E {l.moyenne_a:.3f}, E-chaîne {l.moyenne_b:.3f} "
                              f"(écart {l.difference:+.3f}, +{l.gagne}/-{l.perd}, Wilcoxon p = {l.p:.3g})")
            dv["ecarts"].to_csv(config.DOSSIER_RESULTATS / f"{campagne}_divergences.csv", index=False)
    console.print(f"écrit : results/{campagne}_synthese.csv, results/{campagne}_wilcoxon.csv")


if __name__ == "__main__":
    typer.run(main)
