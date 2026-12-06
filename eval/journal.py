"""Journal de campagne : reprise d'une campagne interrompue sans perte.

Une campagne est découpée en unités (configuration, tâche, répétition). Chaque
unité terminée est ajoutée immédiatement au journal JSONL (écriture + fsync).
À la relance, les unités déjà présentes sont sautées ; une unité interrompue
est refaite, et ses appels LLM déjà faits sortent du cache (ils ne coûtent rien).

La première ligne est un en-tête qui fige le profil de modèles : reprendre une
campagne avec un autre profil est refusé (jamais de mélange de modèles).
"""

import json
import os
import threading
from datetime import datetime
from pathlib import Path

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

    def resultats(self) -> list[dict]:
        return list(self._lignes.values())
