"""Incidents de l'API (429, 503, 504...) et temps perdu, calculés à partir des traces JSONL.

Pour le rapport : combien d'erreurs le fournisseur a renvoyées et combien de
temps les réessais ont coûté.

Mesure, appel par appel (les traces d'une unité sont séquentielles) :
- chaque erreur réessayée laisse une trace « attente » (code, attente_s) ;
- l'appel réussi laisse ensuite une trace « llm » (horodatage de fin, duree_s) ;
- temps perdu d'un appel = de son début jusqu'à la fin de sa dernière attente,
  c'est-à-dire tout sauf l'essai qui a réussi (essais en échec + attentes).
  Si la trace « attente » porte duree_essai_s (traces récentes), on fait la
  somme exacte des essais en échec et des attentes.
- appel abandonné (attentes suivies d'aucun appel réussi : essais épuisés, campagne
  interrompue puis reprise depuis le cache, ou unité encore en cours) : on compte ses
  attentes comme du temps perdu, à part.
Part perdue = temps perdu / (durée des appels réussis + attentes des appels abandonnés).

Usage : uv run python -m eval.incidents --campagne dev_ABC_gemma
"""

import glob
from collections import Counter
from datetime import datetime
from pathlib import Path

import pandas as pd
import typer
from rich.console import Console
from rich.table import Table

from testgen import config
from testgen.tracing import lire_traces

console = Console()


def _instant(trace: dict) -> float:
    return datetime.fromisoformat(trace["horodatage"]).timestamp()


def incidents_trace(chemin: Path | str) -> dict:
    """Bilan d'un fichier de traces (une unité de campagne)."""
    codes: Counter = Counter()
    attente_s = perdu_s = 0.0
    appels_reels = appels_touches = appels_abandonnes = 0
    perdu_abandons_s = 0.0
    duree_appels_s = 0.0
    en_cours: list[dict] = []   # attentes de l'appel en cours

    def perte(attentes: list[dict], fin_appel: dict | None) -> float:
        if all("duree_essai_s" in a for a in attentes):
            return sum(a["attente_s"] + a["duree_essai_s"] for a in attentes)
        if fin_appel is None:
            return sum(a["attente_s"] for a in attentes)
        debut = _instant(fin_appel) - fin_appel.get("duree_s", 0.0)
        fin_derniere_attente = _instant(attentes[-1]) + attentes[-1]["attente_s"]
        return max(fin_derniere_attente - debut, sum(a["attente_s"] for a in attentes))

    chemin = Path(chemin)
    traces = lire_traces(chemin) if chemin.exists() else []
    for t in traces:
        if t["type"] == "attente":
            codes[str(t["entree"].get("code"))] += 1
            attente_s += t.get("attente_s", 0.0)
            en_cours.append(t)
        elif t["type"] == "llm":
            if not t.get("cache"):
                appels_reels += 1
                duree_appels_s += t.get("duree_s", 0.0)
            if en_cours and not t.get("cache"):
                appels_touches += 1
                perdu_s += perte(en_cours, t)
            elif en_cours:                 # réponse finalement prise dans le cache : appel abandonné
                appels_abandonnes += 1
                perdu_abandons_s += perte(en_cours, None)
            en_cours = []
    if en_cours:
        appels_abandonnes += 1
        perdu_abandons_s += perte(en_cours, None)
    return {"codes": dict(codes), "erreurs": sum(codes.values()), "appels_reels": appels_reels,
            "appels_touches": appels_touches, "appels_abandonnes": appels_abandonnes,
            "attente_s": round(attente_s, 1), "temps_perdu_s": round(perdu_s + perdu_abandons_s, 1),
            "duree_appels_s": round(duree_appels_s + perdu_abandons_s, 1)}


def incidents_campagne(nom: str) -> pd.DataFrame:
    """Une ligne par unité (fichier de traces) de la campagne."""
    lignes = []
    for f in sorted(glob.glob(str(config.RACINE / "traces" / nom / "*.jsonl"))):
        bilan = incidents_trace(f)
        configuration = Path(f).stem.split("_HumanEval")[0].split("_library")[0]
        codes = bilan.pop("codes")
        lignes.append({"unite": Path(f).stem, "configuration": configuration, **bilan,
                       **{f"code_{c}": n for c, n in codes.items()}})
    df = pd.DataFrame(lignes)
    return df.fillna(0) if not df.empty else df


def resume(df: pd.DataFrame) -> str:
    """Une phrase citable dans le rapport."""
    if df.empty:
        return "Aucune trace."
    codes = sorted(c for c in df.columns if c.startswith("code_"))
    detail = ", ".join(f"{int(df[c].sum())} × {c[5:]}" for c in codes) or "aucune erreur"
    perdu, total = df.temps_perdu_s.sum(), df.duree_appels_s.sum()
    part = f" ({perdu / total:.0%} du temps passé à attendre le LLM)" if total else ""
    return (f"{int(df.appels_reels.sum())} appels réels réussis, dont {int(df.appels_touches.sum())} après réessai, "
            f"et {int(df.appels_abandonnes.sum())} appels abandonnés ; "
            f"erreurs de l'API : {detail} ; attente de réessai {df.attente_s.sum() / 60:.1f} min, "
            f"temps perdu {perdu / 60:.1f} min{part}.")


def main(campagne: str = "dev_ABC_gemma") -> None:
    df = incidents_campagne(campagne)
    if df.empty:
        console.print(f"Aucune trace pour {campagne}.")
        return
    df.to_csv(config.DOSSIER_RESULTATS / f"{campagne}_incidents.csv", index=False)
    codes = sorted(c for c in df.columns if c.startswith("code_"))
    par_config = df.groupby("configuration")[["appels_reels", "appels_touches", "appels_abandonnes", *codes,
                                              "attente_s",
                                              "temps_perdu_s", "duree_appels_s"]].sum()
    table = Table(title=f"Incidents de l'API — campagne {campagne}")
    for e in ["config", "appels réussis", "après réessai", "abandonnés", *[c[5:] for c in codes], "attente (min)",
              "perdu (min)", "attente LLM (min)"]:
        table.add_column(e, justify="right")
    for c, l in par_config.iterrows():
        table.add_row(c, *(str(int(l[k])) for k in ["appels_reels", "appels_touches", "appels_abandonnes", *codes]),
                      f"{l.attente_s / 60:.1f}", f"{l.temps_perdu_s / 60:.1f}", f"{l.duree_appels_s / 60:.1f}")
    console.print(table)
    console.print(resume(df))


if __name__ == "__main__":
    typer.run(main)
