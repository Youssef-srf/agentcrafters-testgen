"""Tests du limiteur de débit et du journal de campagne (horloge simulée, sans réseau)."""

import pytest

from eval.journal import JournalCampagne, ProfilIncompatible
from testgen import config, debit


class Horloge:
    def __init__(self):
        self.t = 0.0
        self.attentes = []

    def __call__(self):
        return self.t

    def dormir(self, s):
        self.attentes.append(s)
        self.t += s


@pytest.fixture(autouse=True)
def isolement(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DOSSIER_CACHE", tmp_path)
    monkeypatch.setattr(config, "MARGE_DEBIT", 1.0)


def nouveau(rpm=3, tpm=1000, rpj=100):
    h = Horloge()
    lim = debit.Limiteur("m", config.Limite(rpm, tpm, rpj, True), horloge=h, dormir=h.dormir)
    return lim, h


def test_requetes_par_minute():
    lim, h = nouveau(rpm=3)
    for _ in range(3):
        assert lim.acquerir(10)[1] == 0
    _, attente = lim.acquerir(10)  # 4e requête : attendre que la 1re sorte de la fenêtre
    assert attente == pytest.approx(60)


def test_jetons_d_entree_par_minute():
    lim, h = nouveau(rpm=100, tpm=1000)
    lim.acquerir(600)
    h.t = 10
    _, attente = lim.acquerir(600)  # 1200 > 1000 : attendre la sortie de la 1re (t = 60)
    assert h.t == pytest.approx(60) and attente == pytest.approx(50)


def test_correction_par_les_jetons_reels():
    lim, h = nouveau(rpm=100, tpm=1000)
    r, _ = lim.acquerir(900)          # estimation pessimiste
    lim.corriger(r, 100)              # la réponse annonce 100 jetons réels
    assert lim.acquerir(800)[1] == 0  # 100 + 800 <= 1000 : pas d'attente


def test_requete_plus_grosse_que_la_limite_passe_seule():
    lim, _ = nouveau(tpm=1000)
    assert lim.acquerir(5000)[1] == 0


def test_quota_journalier_persistant():
    lim, _ = nouveau(rpm=100, rpj=2)
    lim.acquerir(1)
    lim.acquerir(1)
    assert debit.requetes_du_jour("m") == 2
    autre, _ = nouveau(rpm=100, rpj=2)  # un nouveau processus relit le compteur SQLite
    with pytest.raises(debit.QuotaJournalierEpuise):
        autre.acquerir(1)


def test_journal_reprise_et_ligne_tronquee(tmp_path):
    chemin = tmp_path / "campagne.jsonl"
    j = JournalCampagne(chemin, profil="gemma")
    j.enregistrer("A|HumanEval_0|0", {"score": 0.5})
    with chemin.open("a", encoding="utf-8") as f:
        f.write('{"cle": "A|HumanEval_1|0", "sco')  # arrêt brutal pendant l'écriture
    reprise = JournalCampagne(chemin, profil="gemma")
    assert reprise.deja_fait("A|HumanEval_0|0")
    assert not reprise.deja_fait("A|HumanEval_1|0")


def test_journal_refuse_le_melange_de_profils(tmp_path):
    chemin = tmp_path / "campagne.jsonl"
    JournalCampagne(chemin, profil="gemma")
    with pytest.raises(ProfilIncompatible):
        JournalCampagne(chemin, profil="flash-lite")
