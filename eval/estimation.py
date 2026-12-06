"""Estimation du nombre d'appels LLM et de la durée des campagnes (profil gemma).

Usage : uv run python -m eval.estimation [--traces traces/xxx.jsonl]
Avec --traces, les jetons d'entrée moyens par agent sont MESURÉS dans les
traces au lieu d'être supposés.

Hypothèses (à réviser après l'étape 5) :
- A, B et C (répétition 0) partagent le même premier appel de génération
  (même prompt, même répétition -> cache) : B et le 1er tour de C ne coûtent rien.
- C : 1 appel par tour, ~3 tours en moyenne (arrêt après 2 tours sans progrès).
- D, E et chaîne : le budget de 12 appels est presque toujours atteint
  (critique appelé test par test) -> 11 appels en moyenne, dont ~3 au générateur.
- +10 % de relances de validation pydantic.
- Le goulot est le débit de jetons d'entrée (16 000/min, 14 400 visés), pas les requêtes.
"""

import json
from collections import defaultdict

import typer
from rich.console import Console
from rich.table import Table

from testgen import config
from testgen.tracing import lire_traces

console = Console()
RELANCES = 1.10
JETONS_SUPPOSES = {"generateur": 1_200, "generateur_reflexion": 2_000, "superviseur": 900,
                   "analyste": 1_500, "critique": 1_300}


def jetons_mesures(chemin: str) -> dict[str, float]:
    somme, n = defaultdict(int), defaultdict(int)
    for t in lire_traces(chemin):
        if t.get("type") == "llm" and not t.get("cache"):
            somme[t["agent"]] += t["jetons"].get("entree", 0)
            n[t["agent"]] += 1
    return {a: somme[a] / n[a] for a in somme}


def duree_min(appels_par_modele: dict[str, float], jetons_par_modele: dict[str, float]) -> dict[str, float]:
    """Durée minimale imposée par le débit (requêtes/min et jetons/min), par modèle."""
    res = {}
    for modele, appels in appels_par_modele.items():
        lim = config.LIMITES[modele]
        par_requetes = appels / (lim.requetes_min * config.MARGE_DEBIT)
        par_jetons = jetons_par_modele[modele] / (lim.jetons_entree_min * config.MARGE_DEBIT)
        res[modele] = max(par_requetes, par_jetons)
    return res


def afficher(titre: str, lignes: list[tuple[str, int, str, float]]) -> None:
    """lignes : (configuration, tâches x répétitions, agent, appels par unité)."""
    g, c = config.PROFILS["gemma"]["generateur"], config.PROFILS["gemma"]["critique"]
    appels, jetons = defaultdict(float), defaultdict(float)
    table = Table(title=titre)
    for col in ("configuration", "unités", "appels / unité", "appels"):
        table.add_column(col, justify="right")
    for nom, unites, repartition, _ in lignes:
        total = 0.0
        # Les relances comptent dans le budget : jamais plus de MAX_APPELS_LLM par unité.
        facteur = min(RELANCES, config.MAX_APPELS_LLM / sum(repartition.values()))
        for agent, n in repartition.items():
            modele = g if agent.startswith("generateur") else c
            appels[modele] += unites * n * facteur
            jetons[modele] += unites * n * facteur * JETONS_SUPPOSES[agent]
            total += unites * n * facteur
        table.add_row(nom, str(unites), f"{total / unites:.1f}", f"{total:.0f}")
    console.print(table)
    durees = duree_min(appels, jetons)
    for modele in appels:
        lim = config.LIMITES[modele]
        console.print(f"  {modele}: {appels[modele]:.0f} appels "
                      f"({appels[modele] / (lim.requetes_jour * config.MARGE_DEBIT):.0%} du quota/jour), "
                      f"{jetons[modele] / 1e6:.2f} M jetons d'entrée -> au moins {durees[modele]:.0f} min")
    console.print(f"  [bold]Durée minimale (modèles en parallèle) : {max(durees.values()) / 60:.1f} h[/bold]\n")


def debit_observe(campagne: str, workers: int) -> tuple[float, float]:
    """(appels réussis par fil et par heure, essais par appel réussi) mesurés dans les traces d'une campagne.

    Fenêtre : de la première à la dernière trace de chaque heure pleine d'activité (heures avec >= 5 appels).
    """
    from collections import Counter
    reussis, essais = Counter(), 0
    for fichier in (config.RACINE / "traces" / campagne).glob("*.jsonl"):
        for t in lire_traces(fichier):
            if t["type"] == "llm" and not t.get("cache"):
                reussis[t["horodatage"][:13]] += 1
            essais += t["type"] == "attente"
    actives = [n for n in reussis.values() if n >= 5]
    total = sum(reussis.values())
    return (sum(actives) / len(actives) / workers if actives else 0.0), (total + essais) / max(total, 1)


def duree_observee(appels: float, workers: int, par_fil_heure: float, essais_par_appel: float) -> str:
    lim = config.LIMITES[config.PROFILS["gemma"]["generateur"]]
    heures = appels / (workers * par_fil_heure)
    # Le compteur journalier compte chaque ESSAI (503 compris) : au plus max_jour essais par jour Pacifique.
    max_jour = lim.requetes_jour * config.MARGE_DEBIT
    jours = appels * essais_par_appel / max_jour
    return f"{heures:.0f} h avec {workers} fils ; {appels * essais_par_appel:.0f} essais = {jours:.1f} jour(s) de quota"


def main(traces: str | None = None, campagne_observee: str = "dev_ABC_gemma", workers_observes: int = 4) -> None:
    if traces:
        JETONS_SUPPOSES.update({k: v for k, v in jetons_mesures(traces).items() if k in JETONS_SUPPOSES})
    console.print(f"Jetons d'entrée par appel : {json.dumps({k: round(v) for k, v in JETONS_SUPPOSES.items()})}")

    dev = config.TAILLE_DEV
    afficher("(a) Étape 5 : A, B, C sur les 40 tâches dev (1 répétition)", [
        ("A + B (génération partagée)", dev, {"generateur": 1}, 0),
        ("C (tours 2 et suivants)", dev, {"generateur_reflexion": 2}, 0),
    ])

    t = config.TAILLE_TEST
    multi_agents = {"superviseur": 3, "analyste": 2, "generateur_reflexion": 3, "critique": 3}  # 11 appels
    afficher("(b) Étape 9 : campagne finale sur les 60 tâches test", [
        ("A + B (1 rép.)", t, {"generateur": 1}, 0),
        ("C (rép. 0 : tours 2+, rép. 1-2 complètes)", t, {"generateur": 2, "generateur_reflexion": 4.6}, 0),
        ("D (3 rép.)", t * 3, multi_agents, 0),
        ("E = superviseur (3 rép.)", t * 3, multi_agents, 0),
        ("E en chaîne linéaire (3 rép.)", t * 3, multi_agents, 0),
    ])

    # (c) Campagne finale réelle : une PASSE = A..E et E-chaîne sur les 30 tâches test30, au débit MESURÉ.
    par_fil, essais = debit_observe(campagne_observee, workers_observes)
    n = config.TAILLE_TEST_FINAL
    # Appels réels par unité, mesurés : A 1,34 (dev, relances comprises), B 0 (cache), C +1,0 (dev),
    # D / E / E-chaîne 12 / 12 / 11,5 (essai sous Ollama, budget presque toujours atteint).
    appels = n * (1.34 + 0 + 1.0 + 12 + 12 + 11.5)
    jetons = n * (1_350 + 1_200 + 3 * 10_300)
    lim = config.LIMITES[config.PROFILS["gemma"]["generateur"]]
    sans_503 = max(appels / (lim.requetes_min * config.MARGE_DEBIT), jetons / (lim.jetons_entree_min * config.MARGE_DEBIT))
    console.print(f"(c) Une passe de la campagne finale ({n} tâches x 6 configurations) : ~{appels:.0f} appels, "
                  f"{jetons / 1e6:.1f} M jetons d'entrée")
    console.print(f"  sans 503 (limites du quota) : {sans_503 / 60:.1f} h")
    if par_fil:
        console.print(f"  avec les 503 au débit observé sur {campagne_observee} ({par_fil:.1f} appels réussis par fil et "
                      f"par heure, {essais:.1f} essais par appel) : "
                      + " | ".join(duree_observee(appels, w, par_fil, essais) for w in (4, 8)))


if __name__ == "__main__":
    typer.run(main)
