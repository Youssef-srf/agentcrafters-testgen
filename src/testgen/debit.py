"""Limiteur de débit par modèle : requêtes/min, jetons d'entrée/min, requêtes/jour.

Fenêtre glissante de 60 s, par modèle, partagée par tous les fils du processus :
avant chaque requête on attend que la fenêtre ait la place pour une requête de
plus ET pour ses jetons d'entrée (estimés, puis corrigés par la valeur réelle).

Le compteur journalier est stocké dans SQLite : il survit à un arrêt et se
remet à zéro à minuit, heure du Pacifique (comme les quotas Google). Quand il
est atteint, QuotaJournalierEpuise arrête proprement la campagne, qui reprendra
le lendemain là où elle s'était arrêtée.
"""

import sqlite3
import threading
import time
from collections import deque
from datetime import datetime
from zoneinfo import ZoneInfo

from testgen import config

FENETRE_S = 60.0
CARACTERES_PAR_JETON = 3.0   # estimation prudente (le code compte plus de jetons que la prose)


class QuotaJournalierEpuise(Exception):
    """Plus de requête autorisée aujourd'hui pour ce modèle."""


def estimer_jetons(texte: str) -> int:
    return int(len(texte) / CARACTERES_PAR_JETON) + 1


class Reservation:
    """Une requête inscrite dans la fenêtre ; ses jetons sont corrigés après la réponse."""

    def __init__(self, instant: float, jetons: int):
        self.instant, self.jetons = instant, jetons


class Limiteur:
    def __init__(self, modele: str, limite: config.Limite, *, horloge=time.monotonic, dormir=time.sleep):
        self.modele = modele
        self.max_requetes = max(1, int(limite.requetes_min * config.MARGE_DEBIT))
        self.max_jetons = int(limite.jetons_entree_min * config.MARGE_DEBIT)
        self.max_jour = int(limite.requetes_jour * config.MARGE_DEBIT)
        self._fenetre: deque[Reservation] = deque()
        self._verrou = threading.Lock()
        self._horloge, self._dormir = horloge, dormir

    def _purger(self, maintenant: float) -> None:
        while self._fenetre and maintenant - self._fenetre[0].instant >= FENETRE_S:
            self._fenetre.popleft()

    def acquerir(self, jetons_estimes: int) -> tuple[Reservation, float]:
        """Bloque jusqu'à ce que la requête tienne dans les limites. Renvoie (réservation, attente en s)."""
        verifier_quota_jour(self.modele, self.max_jour)
        debut = self._horloge()
        while True:
            with self._verrou:
                maintenant = self._horloge()
                self._purger(maintenant)
                jetons = sum(r.jetons for r in self._fenetre)
                place_requete = len(self._fenetre) < self.max_requetes
                # Une requête plus grosse que la limite passe seule, fenêtre vide.
                place_jetons = jetons + jetons_estimes <= self.max_jetons or not self._fenetre
                if place_requete and place_jetons:
                    reservation = Reservation(maintenant, jetons_estimes)
                    self._fenetre.append(reservation)
                    incrementer_quota_jour(self.modele)
                    return reservation, maintenant - debut
                attente = self._fenetre[0].instant + FENETRE_S - maintenant
            self._dormir(max(attente, 0.05))

    def corriger(self, reservation: Reservation, jetons_reels: int) -> None:
        with self._verrou:
            reservation.jetons = jetons_reels


_limiteurs: dict[str, Limiteur] = {}
_verrou_global = threading.Lock()


def limiteur(modele: str) -> Limiteur | None:
    """Limiteur partagé du modèle (None si le modèle n'a pas de limite connue, ex. Ollama)."""
    if modele not in config.LIMITES:
        return None
    with _verrou_global:
        if modele not in _limiteurs:
            _limiteurs[modele] = Limiteur(modele, config.LIMITES[modele])
        return _limiteurs[modele]


# --- Compteur journalier persistant ------------------------------------------------
_verrou_jour = threading.Lock()


def jour_quota() -> str:
    """Date du jour au sens des quotas Google (minuit heure du Pacifique)."""
    return datetime.now(ZoneInfo("America/Los_Angeles")).strftime("%Y-%m-%d")


def _connexion() -> sqlite3.Connection:
    config.DOSSIER_CACHE.mkdir(exist_ok=True)
    cnx = sqlite3.connect(config.DOSSIER_CACHE / "quotas.sqlite", check_same_thread=False)
    cnx.execute("CREATE TABLE IF NOT EXISTS quota (modele TEXT, jour TEXT, requetes INTEGER, "
                "PRIMARY KEY (modele, jour))")
    return cnx


def requetes_du_jour(modele: str) -> int:
    with _verrou_jour, _connexion() as cnx:
        ligne = cnx.execute("SELECT requetes FROM quota WHERE modele = ? AND jour = ?",
                            (modele, jour_quota())).fetchone()
    return ligne[0] if ligne else 0


def verifier_quota_jour(modele: str, maximum: int) -> None:
    if requetes_du_jour(modele) >= maximum:
        raise QuotaJournalierEpuise(
            f"{modele} : {maximum} requêtes atteintes aujourd'hui ({jour_quota()}, heure du Pacifique). "
            "Relancer la même commande après minuit (Pacifique) : la campagne reprendra où elle s'est arrêtée."
        )


def incrementer_quota_jour(modele: str) -> None:
    with _verrou_jour, _connexion() as cnx:
        cnx.execute(
            "INSERT INTO quota VALUES (?, ?, 1) ON CONFLICT(modele, jour) DO UPDATE SET requetes = requetes + 1",
            (modele, jour_quota()),
        )
