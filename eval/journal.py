"""Journal de campagne : reprise d'une campagne interrompue sans perte.

Une campagne est découpée en unités (configuration, tâche, répétition). Chaque
unité terminée est ajoutée immédiatement au journal JSONL (écriture + fsync).
À la relance, les unités déjà présentes sont sautées ; une unité interrompue
est refaite, et ses appels LLM déjà faits sortent du cache (ils ne coûtent rien).

La première ligne est un en-tête qui fige le profil de modèles : reprendre une
campagne avec un autre profil est refusé (jamais de mélange de modèles).

Unité « non aboutie » : ligne {"cle", "non_aboutie": true, "raison"} (erreurs API persistantes).
Elle compte comme traitée (la passe peut être complète) mais n'a pas de résultat : l'analyse
exclut sa tâche, et l'affiche. En cas de reprise, la dernière ligne d'une clé l'emporte.

Marquer à la main : uv run python -m eval.journal --campagne dev_ABC_gemma --tache HumanEval_28
                    --configs A,B,C --raison "504 persistants"
"""

import json
import os
import threading
from datetime import datetime
from pathlib import Path

import typer

from testgen import config


class ProfilIncompatible(Exception):
    pass


class JournalCampagne:
    def __init__(self, chemin: Path | str, profil: str | None = None):
        self.chemin = Path(chemin)
        self.profil = profil or config.profil_actif()
        self._verrou = threading.Lock()
        self._lignes: dict[str, dict] = {}
        if self.chemin.exists():
            self._relire()
        else:
            self.chemin.parent.mkdir(parents=True, exist_ok=True)
            self._ecrire({"en_tete": True, "profil": self.profil, "modeles": config.PROFILS[self.profil],
                          "cree_le": datetime.now().isoformat(timespec="seconds")})

    def _relire(self) -> None:
        en_tete = None
        for brut in self.chemin.read_text(encoding="utf-8").splitlines():
            try:
                ligne = json.loads(brut)
            except json.JSONDecodeError:
                continue  # dernière ligne tronquée par un arrêt brutal : l'unité sera refaite
            if ligne.get("en_tete"):
                en_tete = ligne
            elif "cle" in ligne:
                self._lignes[ligne["cle"]] = ligne
        if en_tete and en_tete["profil"] != self.profil:
            raise ProfilIncompatible(
                f"{self.chemin.name} a été commencé avec le profil « {en_tete['profil']} », "
                f"pas « {self.profil} » : on ne mélange pas les modèles dans une campagne."
            )

    def _ecrire(self, ligne: dict) -> None:
        with self._verrou, self.chemin.open("a", encoding="utf-8") as f:
            f.write(json.dumps(ligne, ensure_ascii=False, default=str) + "\n")
            f.flush()
            os.fsync(f.fileno())

    def deja_fait(self, cle: str) -> bool:
        return cle in self._lignes

    def enregistrer(self, cle: str, resultat: dict) -> None:
        ligne = {"cle": cle, "profil": self.profil, **resultat}
        self._ecrire(ligne)
        self._lignes[cle] = ligne

    def marquer_non_aboutie(self, cle: str, raison: str) -> None:
        self.enregistrer(cle, {"non_aboutie": True, "raison": raison[:300],
                               "le": datetime.now().isoformat(timespec="seconds")})

    def oublier_non_abouties(self) -> int:
        """Pour les réessayer : elles redeviennent « à faire » (le fichier n'est pas modifié)."""
        cles = [c for c, l in self._lignes.items() if l.get("non_aboutie")]
        for c in cles:
            del self._lignes[c]
        return len(cles)

    def resultats(self) -> list[dict]:
        """Unités terminées (les non abouties n'ont pas de résultat)."""
        return [l for l in self._lignes.values() if not l.get("non_aboutie")]

    def non_abouties(self) -> list[dict]:
        return [l for l in self._lignes.values() if l.get("non_aboutie")]


def main(campagne: str = typer.Option(...), tache: str = typer.Option(...), configs: str = "A,B,C", passe: int = 0,
         raison: str = "erreurs API persistantes") -> None:
    """Marque « non aboutie » chaque unité (config, tâche, passe) qui n'a pas de résultat."""
    journal = JournalCampagne(config.DOSSIER_RESULTATS / "campagnes" / f"{campagne}.jsonl")
    for c in configs.split(","):
        cle = f"{c.strip()}|{tache}|{passe}"
        if journal.deja_fait(cle):
            print(f"{cle} : déjà dans le journal, inchangé")
        else:
            journal.marquer_non_aboutie(cle, raison)
            print(f"{cle} : non aboutie ({raison})")


if __name__ == "__main__":
    typer.run(main)
