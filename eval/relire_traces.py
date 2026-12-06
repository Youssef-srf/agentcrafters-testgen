"""Relecture de traces : affiche N appels LLM tirés au hasard (graine fixe) dans une campagne.

Usage : uv run python -m eval.relire_traces --campagne dev_ABC_gemma --n 20
Pour chaque appel : unité, agent, modèle, tentative, validité, jetons, prompt (fin) et réponse.
"""

import json
import random

import typer
from rich.console import Console
from rich.panel import Panel

from testgen import config
from testgen.tracing import lire_traces

console = Console()


def main(campagne: str, n: int = 20, graine: int = 0, longueur: int = 1500) -> None:
    appels = []
    for fichier in sorted((config.RACINE / "traces" / campagne).glob("*.jsonl")):
        appels += [(fichier.stem, t) for t in lire_traces(fichier) if t["type"] == "llm"]
    choisis = random.Random(graine).sample(appels, min(n, len(appels)))
    for i, (unite, t) in enumerate(choisis, 1):
        dernier = t["entree"]["conversation"][-1]["texte"]
        try:
            reponse = json.dumps(json.loads(t["sortie_brute"]), indent=1, ensure_ascii=False)
        except (json.JSONDecodeError, TypeError):
            reponse = str(t["sortie_brute"])
        entete = (f"{i}/{len(choisis)} {unite} | {t['agent']} {t['modele']} | tentative {t['tentative']} | "
                  f"valide={t['valide']} | cache={t['cache']} | jetons={t['jetons']}")
        console.print(Panel(f"[dim]…{dernier[-600:]}[/dim]\n\n{reponse[:longueur]}"
                            + (f"\n[red]{t['erreur_validation'][:400]}[/red]" if t.get("erreur_validation") else ""),
                            title=entete, title_align="left"))


if __name__ == "__main__":
    typer.run(main)
