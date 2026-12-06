"""Relecture de traces : N appels LLM tirés au hasard (graine fixe) dans une campagne.

Usage :
  uv run python -m eval.relire_traces --campagne dev_ABC_gemma --n 20            # affiche les appels
  uv run python -m eval.relire_traces --campagne dev_ABC_gemma --n 20 --classer  # + classement des échecs

Affichage : unité, agent, modèle, tentative, validité, jetons, prompt (fin) et réponse.

--classer (aucun appel LLM, exécution dans le bac à sable) : pour chaque appel tiré,
- sortie non valide (pydantic) -> catégorie « format » ;
- sinon les tests produits sont réexécutés 3 fois sur le code correct ; chaque test qui échoue est
  pré-classé d'après son message : délai, import, oracle faux (assertion fausse), autre ;
- chaque mutant survivant de la suite FINALE de l'unité (tests valides du journal, ce qui compte dans le
  tableau) est confronté aux tests d'origine : s'ils ne le tuent pas non plus, il est « mutant équivalent ? »
  (à confirmer en lisant le diff), sinon « lacune ». Une fois par unité.
Les réponses identiques (partagées par le cache entre A, B et C) ne sont classées qu'une fois.
Le tirage n'est stable que si la campagne est finie (de nouvelles traces changent la population).
Sortie : results/relecture_<campagne>.csv (une ligne par échec).
"""

import hashlib
import json
import random
import re

import pandas as pd
import typer
from rich.console import Console
from rich.markup import escape
from rich.panel import Panel
from rich.table import Table

from eval.journal import JournalCampagne
from eval.verite_terrain import tests_origine
from testgen import config
from testgen.execution import executer_suite
from testgen.mutation import analyser_mutation
from testgen.schemas import GeneratedTest, SuiteGeneree
from testgen.tasks import charger_tache
from testgen.tracing import lire_traces

console = Console()


def tirer(campagne: str, n: int, graine: int) -> list[tuple[str, dict]]:
    """(unité, trace) de n appels LLM tirés au hasard, toujours les mêmes pour une graine donnée."""
    appels = []
    for fichier in sorted((config.RACINE / "traces" / campagne).glob("*.jsonl")):
        appels += [(fichier.stem, t) for t in lire_traces(fichier) if t["type"] == "llm"]
    return random.Random(graine).sample(appels, min(n, len(appels)))


def categorie_echec(message: str) -> str:
    """Pré-classement d'un test qui échoue sur le code CORRECT, d'après son message."""
    if re.search(r"Timeout|timed out", message):
        return "délai"
    if re.search(r"ModuleNotFoundError|ImportError|NameError", message):
        return "import"
    if re.search(r"AssertionError|assert |DID NOT RAISE", message):
        return "oracle faux"
    return "autre"


def classer(campagne: str, choisis: list[tuple[str, dict]]) -> pd.DataFrame:
    journal = {l["cle"]: l for l in JournalCampagne(config.DOSSIER_RESULTATS / "campagnes" / f"{campagne}.jsonl").resultats()}
    lignes, vus, unites_vues = [], {}, set()
    for i, (unite, t) in enumerate(choisis, 1):
        configuration, task_id, rep = re.match(r"(.+?)_(HumanEval_\d+|library_api)_r(\d+)$", unite).groups()
        base = {"appel": i, "unite": unite, "agent": t["agent"], "tentative": t["tentative"]}
        avant = len(lignes)
        tache = charger_tache(task_id)
        # 1. la réponse de cet appel : format, puis tests qui échouent sur le code correct
        if not t["valide"]:
            premiere = (t.get("erreur_validation") or "").splitlines()
            lignes.append({**base, "type": "sortie", "nom": "", "categorie": "format",
                           "detail": " ".join(premiere[1:2]).strip()[:200]})
        else:
            empreinte = hashlib.sha256(t["sortie_brute"].encode()).hexdigest()
            if empreinte in vus:
                lignes.append({**base, "type": "doublon", "nom": "", "categorie": "",
                               "detail": f"même réponse que l'appel {vus[empreinte]} (cache)"})
            else:
                vus[empreinte] = i
                tests = SuiteGeneree.model_validate_json(t["sortie_brute"]).tests
                rapport = executer_suite(tache.source, tests, mutation=False)
                for nom in (n for n in rapport.statuts if n not in rapport.valides):
                    message = rapport.messages.get(nom, "") or str(rapport.statuts[nom])
                    lignes.append({**base, "type": "test", "nom": nom, "categorie": categorie_echec(message),
                                   "detail": " ".join(message.split())[:300]})
        # 2. mutants survivants de la suite finale de l'unité (une fois par unité)
        ligne_journal = journal.get(f"{configuration}|{task_id}|{rep}")
        if ligne_journal and unite not in unites_vues:
            unites_vues.add(unite)
            suite = [GeneratedTest(**x) for x in ligne_journal["tests"] if x["nom"] in ligne_journal["valides"]]
            rapport = executer_suite(tache.source, suite, mutation=True) if suite else None
            survivants = rapport.mutation.survivants if rapport and rapport.mutation else []
            if survivants:
                origine = analyser_mutation(tache.source, tests_origine(task_id), mutants=survivants)
                for m in survivants:
                    lignes.append({**base, "type": "mutant", "nom": m.id,
                                   "categorie": "lacune" if origine.tueurs[m.id] else "mutant équivalent ?",
                                   "detail": m.description})
        if len(lignes) == avant:
            lignes.append({**base, "type": "aucun", "nom": "", "categorie": "", "detail": "aucun échec"})
        console.print(f"[dim]{i}/{len(choisis)} {unite} classé[/dim]")
    return pd.DataFrame(lignes)


def main(campagne: str = "dev_ABC_gemma", n: int = 20, graine: int = 0, longueur: int = 1500,
         classer_echecs: bool = typer.Option(False, "--classer")) -> None:
    choisis = tirer(campagne, n, graine)
    if classer_echecs:
        df = classer(campagne, choisis)
        chemin = config.DOSSIER_RESULTATS / f"relecture_{campagne}.csv"
        df.to_csv(chemin, index=False)
        table = Table(title=f"Échecs des {len(choisis)} appels relus ({campagne})")
        for c in ["appel", "unite", "type", "nom", "categorie", "detail"]:
            table.add_column(c)
        for r in df.itertuples():
            table.add_row(str(r.appel), r.unite, r.type, r.nom, r.categorie, escape(str(r.detail)[:120]))
        console.print(table)
        console.print(df[df.categorie != ""].groupby(["type", "categorie"]).size().to_string())
        console.print(f"écrit : {chemin.relative_to(config.RACINE)}")
        return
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
