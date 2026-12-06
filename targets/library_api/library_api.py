"""Service FastAPI « bibliothèque » : cible d'intégration du projet (étape 8).

Chaque appel à creer_app() renvoie une application neuve, avec sa propre base
SQLite en mémoire et vide : les tests sont indépendants les uns des autres.
"""

import sqlite3
import threading

from fastapi import FastAPI, HTTPException, Query, Response
from pydantic import BaseModel, Field

MAX_EMPRUNTS = 3        # emprunts en cours par membre
DUREE_PRET = 14         # jours sans pénalité
PENALITE_JOUR = 0.5     # euros par jour de retard

SCHEMA = """
CREATE TABLE livres (id INTEGER PRIMARY KEY, titre TEXT NOT NULL, auteur TEXT NOT NULL,
                     annee INTEGER NOT NULL, exemplaires INTEGER NOT NULL);
CREATE TABLE membres (id INTEGER PRIMARY KEY, nom TEXT NOT NULL, email TEXT NOT NULL);
CREATE TABLE emprunts (id INTEGER PRIMARY KEY, livre_id INTEGER NOT NULL, membre_id INTEGER NOT NULL,
                       rendu INTEGER NOT NULL DEFAULT 0, penalite REAL NOT NULL DEFAULT 0);
"""


class LivreIn(BaseModel):
    titre: str = Field(min_length=1)
    auteur: str = Field(min_length=1)
    annee: int = Field(ge=0, le=2100)
    exemplaires: int = Field(ge=1)


class MembreIn(BaseModel):
    nom: str = Field(min_length=1)
    email: str = Field(pattern=r"^\s*[^@\s]+@[^@\s]+\s*$")   # espaces autour tolérés (retirés)


class EmpruntIn(BaseModel):
    livre_id: int
    membre_id: int


class RetourIn(BaseModel):
    jours: int = Field(ge=0)   # durée effective du prêt, en jours


def creer_app() -> FastAPI:
    app = FastAPI(title="Bibliothèque")
    db = sqlite3.connect(":memory:", check_same_thread=False)
    db.row_factory = sqlite3.Row
    db.executescript(SCHEMA)
    verrou = threading.Lock()

    def lire(sql, params=()):
        with verrou:
            return [dict(ligne) for ligne in db.execute(sql, params).fetchall()]

    def ecrire(sql, params):
        with verrou:
            curseur = db.execute(sql, params)
            db.commit()
            return curseur.lastrowid

    def disponibles(livre):
        en_cours = lire("SELECT id FROM emprunts WHERE livre_id = ? AND rendu = 0", (livre["id"],))
        return livre["exemplaires"] - len(en_cours)

    def livre_ou_404(livre_id):
        lignes = lire("SELECT * FROM livres WHERE id = ?", (livre_id,))
        if not lignes:
            raise HTTPException(404, "livre introuvable")
        return {**lignes[0], "disponibles": disponibles(lignes[0])}

    def membre_ou_404(membre_id):
        lignes = lire("SELECT * FROM membres WHERE id = ?", (membre_id,))
        if not lignes:
            raise HTTPException(404, "membre introuvable")
        return lignes[0]

    def emprunt_json(ligne):
        return {"id": ligne["id"], "livre_id": ligne["livre_id"], "membre_id": ligne["membre_id"],
                "rendu": bool(ligne["rendu"]), "penalite": ligne["penalite"]}

    @app.post("/livres", status_code=201)
    def creer_livre(livre: LivreIn):
        if lire("SELECT id FROM livres WHERE titre = ? AND auteur = ?", (livre.titre, livre.auteur)):
            raise HTTPException(409, "livre déjà enregistré")
        livre_id = ecrire("INSERT INTO livres (titre, auteur, annee, exemplaires) VALUES (?, ?, ?, ?)",
                          (livre.titre, livre.auteur, livre.annee, livre.exemplaires))
        return livre_ou_404(livre_id)

    @app.get("/livres")
    def lister_livres(auteur: str | None = None, limite: int = Query(10, ge=1, le=50),
                      decalage: int = Query(0, ge=0)):
        page = (limite, decalage)
        if auteur is None:
            lignes = lire("SELECT id FROM livres ORDER BY id LIMIT ? OFFSET ?", page)
        else:
            lignes = lire("SELECT id FROM livres WHERE auteur = ? ORDER BY id LIMIT ? OFFSET ?", (auteur, *page))
        return [livre_ou_404(ligne["id"]) for ligne in lignes]

    @app.get("/livres/{livre_id}")
    def lire_livre(livre_id: int):
        return livre_ou_404(livre_id)

    @app.delete("/livres/{livre_id}", status_code=204)
    def supprimer_livre(livre_id: int):
        livre = livre_ou_404(livre_id)
        if livre["disponibles"] < livre["exemplaires"]:
            raise HTTPException(409, "exemplaires encore empruntés")
        ecrire("DELETE FROM livres WHERE id = ?", (livre_id,))
        return Response(status_code=204)

    @app.post("/membres", status_code=201)
    def creer_membre(membre: MembreIn):
        email = membre.email.strip().lower()
        if lire("SELECT id FROM membres WHERE email = ?", (email,)):
            raise HTTPException(409, "email déjà utilisé")
        membre_id = ecrire("INSERT INTO membres (nom, email) VALUES (?, ?)", (membre.nom, email))
        return {"id": membre_id, "nom": membre.nom, "email": email}

    @app.get("/membres/{membre_id}/emprunts")
    def emprunts_du_membre(membre_id: int):
        membre_ou_404(membre_id)
        lignes = lire("SELECT * FROM emprunts WHERE membre_id = ? AND rendu = 0 ORDER BY id", (membre_id,))
        return [emprunt_json(ligne) for ligne in lignes]

    @app.post("/emprunts", status_code=201)
    def emprunter(emprunt: EmpruntIn):
        livre = livre_ou_404(emprunt.livre_id)
        membre_ou_404(emprunt.membre_id)
        if livre["disponibles"] <= 0:
            raise HTTPException(409, "aucun exemplaire disponible")
        en_cours = lire("SELECT id FROM emprunts WHERE membre_id = ? AND rendu = 0", (emprunt.membre_id,))
        if len(en_cours) >= MAX_EMPRUNTS:
            raise HTTPException(409, "limite d'emprunts atteinte")
        emprunt_id = ecrire("INSERT INTO emprunts (livre_id, membre_id) VALUES (?, ?)",
                            (emprunt.livre_id, emprunt.membre_id))
        return emprunt_json(lire("SELECT * FROM emprunts WHERE id = ?", (emprunt_id,))[0])

    @app.post("/emprunts/{emprunt_id}/retour")
    def rendre(emprunt_id: int, retour: RetourIn):
        lignes = lire("SELECT * FROM emprunts WHERE id = ?", (emprunt_id,))
        if not lignes:
            raise HTTPException(404, "emprunt introuvable")
        if lignes[0]["rendu"]:
            raise HTTPException(409, "emprunt déjà rendu")
        retard = max(0, retour.jours - DUREE_PRET)
        penalite = retard * PENALITE_JOUR
        ecrire("UPDATE emprunts SET rendu = 1, penalite = ? WHERE id = ?", (penalite, emprunt_id))
        return {**emprunt_json({**lignes[0], "rendu": 1, "penalite": penalite}), "retard": retard}

    return app
