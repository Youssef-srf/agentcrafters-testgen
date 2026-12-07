"""Figures PDF et tableaux LaTeX (booktabs) du rapport, à partir d'une campagne.

Usage : uv run python -m eval.figures --campagne test_final_gemma --partie test

Sorties :
- results/figures/ablation.pdf   : une case par métrique, configurations en abscisse (moyenne et IC 95 %),
                                   tests d'origine en pointillé gris ;
- results/figures/cout_gain.pdf  : appels LLM par unité (coût) contre score de mutation et bug détecté (gain) ;
- results/tables/ablation.tex    : A -> E, qualité et p de Wilcoxon (Holm) contre la configuration précédente ;
- results/tables/topologies.tex  : E superviseur contre E en chaîne linéaire (même budget) ;
- results/tables/cout.tex        : appels, jetons, incidents de l'API et rejet du critique (pas de durée :
                                   elle dépend du cache partagé et des 503, non comparable) ;
- results/tables/cible.tex       : avec --descriptif (cible FastAPI, une tâche) : moyenne des passes terminées,
                                   bugs injectés détectés, sans test statistique (seul fichier écrit).
Nombres à virgule décimale partout. Les tableaux demandent \\usepackage{booktabs} dans le préambule.
"""

import matplotlib

matplotlib.use("Agg")   # pas d'affichage : écriture des PDF seulement
import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402
from matplotlib.ticker import FuncFormatter  # noqa: E402
import typer  # noqa: E402
from rich.console import Console  # noqa: E402

from eval.metrics import ABLATION, NOMS, ORIGINE, TOPOLOGIE, tout_calculer  # noqa: E402
from testgen import config  # noqa: E402

console = Console()
FIGURES = config.DOSSIER_RESULTATS / "figures"
TABLES = config.DOSSIER_RESULTATS / "tables"

# Une seule série par case (les configurations sont en abscisse, nommées) : une couleur suffit.
SERIE = "#257de0"
REFERENCE = "#666666"
TEXTE, TEXTE_2, GRILLE = "#191919", "#666666", "#e5e5e5"
LIBELLES = {"A": "A", "B": "B", "C": "C", "D": "D", "E": "E", "E-chaine": "E\n(chaîne)"}
NOM_AFFICHE = {"E-chaine": "E-chaîne"}
# Étiquettes de cout_gain.pdf : décalage (points) et alignement par configuration, pour qu'elles ne se
# chevauchent pas (A, B à gauche ; C à droite ; D au-dessus ; E au-dessous ; E-chaîne à gauche).
POSITIONS = {"A": (-7, -3, "right"), "B": (-7, -3, "right"), "C": (7, -3, "left"), "D": (0, 7, "center"),
             "E": (0, -14, "center"), "E-chaine": (-7, -3, "right")}

plt.rcParams.update({
    "font.family": "DejaVu Sans", "font.size": 10, "axes.edgecolor": GRILLE, "axes.labelcolor": TEXTE_2,
    "xtick.color": TEXTE_2, "ytick.color": TEXTE_2, "axes.titlesize": 10, "axes.titlecolor": TEXTE,
    "pdf.fonttype": 42,   # polices TrueType incorporées (texte sélectionnable dans le PDF)
})


def _virgule_axe(valeur, _pos) -> str:
    return f"{valeur:g}".replace(".", ",")


def _axes_sobres(ax) -> None:
    ax.yaxis.set_major_formatter(FuncFormatter(_virgule_axe))
    ax.spines[["top", "right"]].set_visible(False)
    ax.grid(axis="y", color=GRILLE, linewidth=0.6)
    ax.set_axisbelow(True)


# --- Figures --------------------------------------------------------------------------------------
def figure_ablation(syn: pd.DataFrame, configs: list[str], chemin) -> None:
    metriques = ["couverture_branches", "score_mutation", "bug_detecte", "taux_valides"]
    fig, axes = plt.subplots(2, 2, figsize=(7, 5), sharey=False)
    s = syn.set_index("configuration")
    for ax, m in zip(axes.flatten(), metriques):
        x = list(range(len(configs)))
        moy = [s.loc[c, m] * 100 for c in configs]
        bas = [(s.loc[c, m] - s.loc[c, f"{m}_bas"]) * 100 for c in configs]
        haut = [(s.loc[c, f"{m}_haut"] - s.loc[c, m]) * 100 for c in configs]
        ax.errorbar(x, moy, yerr=[bas, haut], fmt="o", color=SERIE, ecolor=SERIE, elinewidth=1.5,
                    capsize=0, markersize=6, markeredgecolor="white", markeredgewidth=1.5, zorder=3)
        if ORIGINE in s.index and pd.notna(s.loc[ORIGINE, m]):
            ref = s.loc[ORIGINE, m] * 100
            ax.axhline(ref, color=REFERENCE, linestyle=(0, (4, 3)), linewidth=1, zorder=2)
        ax.set_xticks(x, [LIBELLES.get(c, c) for c in configs])
        ax.set_xlim(-0.5, len(configs) - 0.5)
        ax.set_title(NOMS[m] + " (%)", loc="left")
        bas_min = min(v - b for v, b in zip(moy, bas) if pd.notna(v - b))
        ax.set_ylim(max(0, min(bas_min, s.loc[ORIGINE, m] * 100 if ORIGINE in s.index else 100) - 5), 101)
        _axes_sobres(ax)
    # Pas de titre interne : la légende de la figure est dans le rapport (moyenne, IC 95 %, pointillé = origine).
    fig.tight_layout()
    fig.savefig(chemin)
    plt.close(fig)


def figure_cout_gain(syn: pd.DataFrame, configs: list[str], chemin) -> None:
    s = syn.set_index("configuration")
    fig, axes = plt.subplots(1, 2, figsize=(7.5, 3.4))
    for ax, m in zip(axes, ["score_mutation", "bug_detecte"]):
        x = [s.loc[c, "appels_llm"] for c in configs]
        y = [s.loc[c, m] * 100 for c in configs]
        ax.plot(x, y, "o", color=SERIE, markersize=7, markeredgecolor="white", markeredgewidth=1.5, zorder=3)
        groupes: dict[tuple[float, float], list[str]] = {}   # points confondus : une seule étiquette « A = B »
        for c, xi, yi in zip(configs, x, y):
            groupes.setdefault((round(xi, 3), round(yi, 3)), []).append(c)
        for (xi, yi), noms in groupes.items():
            dx, dy, ha = POSITIONS.get(noms[0], (6, 4, "left"))
            ax.annotate(" = ".join(NOM_AFFICHE.get(n, n) for n in noms), (xi, yi), xytext=(dx, dy),
                        textcoords="offset points", fontsize=9, color=TEXTE, ha=ha)
        xmax = max(x) * 1.15 + 0.5
        if ORIGINE in s.index:
            ref = s.loc[ORIGINE, m] * 100
            ax.axhline(ref, color=REFERENCE, linestyle=(0, (4, 3)), linewidth=1, zorder=2)
            # au milieu de l'axe, là où il n'y a aucun point (A, B, C à gauche ; D, E à droite)
            ax.annotate("tests d'origine", (xmax / 2, ref), xytext=(0, 3), textcoords="offset points",
                        fontsize=8.5, color=TEXTE_2, ha="center")
        ax.set_xlabel("appels LLM par unité (moyenne)")
        ax.set_title(NOMS[m] + " (%)", loc="left")
        ax.set_xlim(-1.4, xmax)   # marge à gauche pour les étiquettes de A et B
        ax.set_xticks([t for t in ax.get_xticks() if 0 <= t <= xmax])
        ax.margins(y=0.15)
        _axes_sobres(ax)
        ax.xaxis.set_major_formatter(FuncFormatter(_virgule_axe))
    fig.tight_layout()
    fig.savefig(chemin)
    plt.close(fig)


# --- Tableaux LaTeX ----------------------------------------------------------------------------------
def _pct(x) -> str:
    return "--" if pd.isna(x) else f"{x * 100:.1f}".replace(".", ",")


def _p(x) -> str:
    if pd.isna(x):
        return "--"
    return r"$<$0,001" if x < 0.001 else f"{x:.3f}".replace(".", ",")


def _virgule(texte: str) -> str:
    return texte.replace(".", ",")


def _tableau(colonnes: str, entete: list[str], lignes: list[list[str]], legende: str, etiquette: str,
             notes: str = "") -> str:
    corps = "\n".join("    " + " & ".join(l) + r" \\" for l in lignes)
    return (
        "% Généré par eval/figures.py : ne pas modifier à la main.\n"
        "\\begin{table}[htbp]\n  \\centering\n  \\small\n"
        f"  \\caption{{{legende}}}\n  \\label{{{etiquette}}}\n"
        f"  \\begin{{tabular}}{{{colonnes}}}\n    \\toprule\n"
        f"    {' & '.join(entete)} \\\\\n    \\midrule\n{corps}\n    \\bottomrule\n  \\end{{tabular}}\n"
        + (f"  \\par\\smallskip\\footnotesize {notes}\n" if notes else "")
        + "\\end{table}\n"
    )


def p_contre(wil: pd.DataFrame, a: str, b: str, m: str) -> float:
    l = wil[(wil.a == a) & (wil.b == b) & (wil.metrique == m)]
    return l.p_holm.iloc[0] if len(l) else float("nan")


def table_ablation(syn: pd.DataFrame, wil: pd.DataFrame, configs: list[str]) -> str:
    s = syn.set_index("configuration")
    precedente = {b: a for a, b in ABLATION}
    lignes = []
    for c in [c for c in configs if c != "E-chaine"] + ([ORIGINE] if ORIGINE in s.index else []):
        l = s.loc[c]
        a = precedente.get(c)
        lignes.append([
            "tests d'origine" if c == ORIGINE else c, str(int(l.taches)), _pct(l.taux_valides),
            _pct(getattr(l, "taux_acceptes", float("nan"))), _pct(l.couverture_lignes), _pct(l.couverture_branches), _pct(l.score_mutation),
            _p(p_contre(wil, a, c, "score_mutation")) if a else "--", _pct(l.bug_detecte),
            _p(p_contre(wil, a, c, "bug_detecte")) if a else "--",
        ])
    return _tableau(
        "lrrrrrrrrr",
        ["Config.", "Tâches", "Valides", "Acceptés", "Lignes", "Branches", "Mutation", "$p$", "Bug dét.", "$p$"],
        [[_virgule(x) for x in l] for l in lignes],
        "Ablation : chaque configuration ajoute une brique à la précédente (moyennes en \\%).",
        "tab:ablation",
        "$p$ : Wilcoxon signé apparié contre la configuration précédente, sur les tâches communes, "
        "corrigé par Holm. Valides : tests exécutés qui passent 3 fois sur 3 sur le code correct (même définition "
        "pour toutes les configurations). Acceptés : tests générés retenus par le filtre (D et E). "
        "A : un appel ; B : + exécution ; C : + réflexion ; D : + agents et critique ; E : + mutants survivants.",
    )


def table_topologies(syn: pd.DataFrame, wil: pd.DataFrame, dv: dict | None = None) -> str:
    s = syn.set_index("configuration")
    lignes = []
    for c, nom in [("E", "Superviseur (étoile)"), ("E-chaine", "Chaîne linéaire")]:
        if c not in s.index:
            continue
        l = s.loc[c]
        lignes.append([nom, str(int(l.taches)), _pct(l.couverture_branches), _pct(l.score_mutation),
                       _pct(l.bug_detecte), _virgule(f"{l.appels_llm:.1f}"), f"{l.jetons_entree:.0f}"])
    a, b = TOPOLOGIE[0]
    lignes.append(["$p$ (Wilcoxon, Holm)", "", _p(p_contre(wil, a, b, "couverture_branches")),
                   _p(p_contre(wil, a, b, "score_mutation")), _p(p_contre(wil, a, b, "bug_detecte")),
                   _p(p_contre(wil, a, b, "appels_llm")), _p(p_contre(wil, a, b, "jetons_entree"))])
    note = ("Les deux topologies partagent le cache des réponses (tirages communs) : leurs résultats ne "
            "diffèrent que lorsque le superviseur choisit un autre chemin que la chaîne.")
    if dv and "ecarts" in dv:
        e = dv["ecarts"].set_index("metrique")
        lignes.append([f"Chemins différents : {dv['unites_divergentes']}/{dv['unites']} unités", "",
                       *[_pct(e.loc[m, "difference"]) for m in ("couverture_branches", "score_mutation", "bug_detecte")],
                       f"{e.loc['appels_llm', 'difference']:+.1f}", ""])
        note += (" Dernière ligne : écart moyen (chaîne $-$ superviseur, en points) sur ces seules unités "
                 f"({len(dv['taches_divergentes'])} tâches sur {dv['taches']}).")
    elif dv:
        note += f" Chemins différents : 0 unité sur {dv['unites']}."
    return _tableau(
        "lrrrrrr", ["Topologie", "Tâches", "Branches", "Mutation", "Bug dét.", "Appels", "Jetons entrée"],
        [[_virgule(x) for x in l] for l in lignes],
        "Configuration E : superviseur contre chaîne linéaire, même budget (12 appels).", "tab:topologies", note,
    )


def table_cout(syn: pd.DataFrame, incidents: pd.DataFrame, configs: list[str]) -> str:
    s = syn.set_index("configuration")
    inc = incidents.groupby("configuration") if not incidents.empty and "configuration" in incidents else None
    lignes = []
    for c in configs:
        l = s.loc[c]
        erreurs = perdu = "--"
        if inc is not None and c in inc.groups:
            g = inc.get_group(c)
            erreurs = f"{g.erreurs.sum() / len(g):.1f}"
            perdu = f"{g.temps_perdu_s.sum() / len(g) / 60:.1f}"
        rejet = getattr(l, "rejet_critique", float("nan"))
        lignes.append([c, _virgule(f"{l.appels_llm:.1f}"), f"{l.jetons_entree:.0f}", f"{l.jetons_sortie:.0f}",
                       _virgule(erreurs), _virgule(perdu), _pct(rejet)])
    return _tableau(
        "lrrrrrr",
        ["Config.", "Appels", "Jetons entrée", "Jetons sortie", "Erreurs API", "Perdu (min)",
         "Rejet critique (\\%)"],
        lignes,
        "Coût moyen par unité (tâche $\\times$ répétition).", "tab:cout",
        "Erreurs API : réponses 429/5xx de Google AI Studio (offre gratuite), suivies d'une attente "
        "exponentielle ; perdu : temps d'attente de ces réessais. Rejet critique : part des tests jugés par le "
        "critique dont la grille est inférieure à 5/6 (D et E seulement).",
    )


def table_cible(syn: pd.DataFrame, bugs: pd.DataFrame, configs: list[str]) -> str:
    s, b = syn.set_index("configuration"), bugs.set_index("configuration")
    noms_bugs = [c for c in bugs.columns if c.startswith("bug_")]
    lignes = []
    for c in configs + ([ORIGINE] if ORIGINE in s.index else []):
        l = s.loc[c]
        if c == ORIGINE:
            passes, detail = "--", ["oui" if l.bug_detecte == 1 else "?"] * len(noms_bugs)
        else:
            n = int(b.loc[c, "passes"])
            passes, detail = str(n), [f"{round(b.loc[c, x] * n)}/{n}" for x in noms_bugs]
        lignes.append(["tests de référence" if c == ORIGINE else c, passes, _pct(l.taux_valides),
                       _pct(l.couverture_lignes), _pct(l.couverture_branches), _pct(l.score_mutation),
                       _pct(l.bug_detecte), *detail])
    return _tableau(
        "lr" + "r" * 5 + "c" * len(noms_bugs),
        ["Config.", "Passes", "Valides", "Lignes", "Branches", "Mutation", "Bugs dét.",
         *[x.replace("_", r"\_") for x in noms_bugs]],
        lignes,
        r"Cible d'intégration \texttt{library\_api} : moyenne des passes terminées (en \%).", "tab:cible",
        "Une seule tâche : résultats descriptifs, sans test statistique. Une passe non aboutie (erreurs 503) "
        "est retirée sans exclure la configuration. Valides : tests exécutés qui passent 3 fois sur 3 sur le "
        "code correct. Bugs dét. : part des 5 bugs injectés que la suite verte fait échouer ; colonnes "
        r"bug\_0$n$ : nombre de passes où ce bug est détecté.",
    )


def main(campagne: str = "dev_ABC_gemma", partie: str = "dev",
         descriptif: bool = typer.Option(False, help="cible : écrit seulement results/tables/cible.tex")) -> None:
    r = tout_calculer(campagne, partie, descriptif)
    syn, wil, configs = r["synthese"], r["wilcoxon"], r["configs"]
    FIGURES.mkdir(parents=True, exist_ok=True)
    TABLES.mkdir(parents=True, exist_ok=True)
    if descriptif:
        (TABLES / "cible.tex").write_text(table_cible(syn, r["bugs"], configs), encoding="utf-8")
        console.print(f"Campagne {campagne} (mode descriptif) : écrit results/tables/cible.tex")
        return
    figure_ablation(syn, configs, FIGURES / "ablation.pdf")
    figure_cout_gain(syn, configs, FIGURES / "cout_gain.pdf")
    (TABLES / "ablation.tex").write_text(table_ablation(syn, wil, configs), encoding="utf-8")
    (TABLES / "topologies.tex").write_text(table_topologies(syn, wil, r["divergences"]), encoding="utf-8")
    (TABLES / "cout.tex").write_text(table_cout(syn, r["incidents"], configs), encoding="utf-8")
    console.print(f"Campagne {campagne} ({', '.join(configs)}) : écrit results/figures/ablation.pdf, "
                  "cout_gain.pdf ; results/tables/ablation.tex, topologies.tex, cout.tex")


if __name__ == "__main__":
    typer.run(main)
