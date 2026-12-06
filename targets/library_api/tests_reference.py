"""Suite de référence écrite à la main (équivalent des tests d'origine de HumanEval).

Réservée à l'évaluation (eval/cible.py) : jamais montrée aux agents.
"""

import pytest
from fastapi.testclient import TestClient

from solution import *  # noqa: F401,F403


def nouveau_client():
    return TestClient(creer_app())


def livre(client, titre="Dune", auteur="Herbert", annee=1965, exemplaires=1):
    return client.post("/livres", json={"titre": titre, "auteur": auteur, "annee": annee,
                                        "exemplaires": exemplaires})


def membre(client, nom="Ada", email="ada@exemple.fr"):
    return client.post("/membres", json={"nom": nom, "email": email})


def test_creation_et_lecture_d_un_livre():
    c = nouveau_client()
    r = livre(c, exemplaires=2)
    assert r.status_code == 201
    assert r.json() == {"id": 1, "titre": "Dune", "auteur": "Herbert", "annee": 1965, "exemplaires": 2,
                        "disponibles": 2}
    assert c.get("/livres/1").json()["titre"] == "Dune"
    assert c.get("/livres/2").status_code == 404


def test_livre_en_double_et_corps_invalide():
    c = nouveau_client()
    livre(c)
    assert livre(c).status_code == 409
    assert livre(c, auteur="Autre").status_code == 201
    assert livre(c, titre="X", exemplaires=0).status_code == 422
    assert livre(c, titre="Y", annee=2101).status_code == 422


def test_liste_filtre_par_auteur():
    c = nouveau_client()
    livre(c, "A", "Herbert")
    livre(c, "B", "Asimov")
    livre(c, "C", "Herbert")
    assert [l["titre"] for l in c.get("/livres", params={"auteur": "Herbert"}).json()] == ["A", "C"]


def test_pagination_limite_et_decalage():
    c = nouveau_client()
    for i in range(1, 6):
        livre(c, titre=f"T{i}")
    assert [l["id"] for l in c.get("/livres", params={"limite": 2, "decalage": 2}).json()] == [3, 4]
    assert [l["id"] for l in c.get("/livres", params={"limite": 10, "decalage": 4}).json()] == [5]
    assert c.get("/livres", params={"limite": 0}).status_code == 422


def test_email_normalise_et_doublon_sans_casse():
    c = nouveau_client()
    r = membre(c, email="  Ada@Exemple.FR ")
    assert r.status_code == 201 and r.json()["email"] == "ada@exemple.fr"
    assert membre(c, nom="Autre", email="ADA@exemple.fr").status_code == 409
    assert membre(c, email="pas-un-email").status_code == 422


def test_emprunt_diminue_les_disponibles():
    c = nouveau_client()
    livre(c, exemplaires=2)
    membre(c)
    r = c.post("/emprunts", json={"livre_id": 1, "membre_id": 1})
    assert r.status_code == 201
    assert r.json() == {"id": 1, "livre_id": 1, "membre_id": 1, "rendu": False, "penalite": 0}
    assert c.get("/livres/1").json()["disponibles"] == 1


def test_emprunt_livre_ou_membre_inconnu():
    c = nouveau_client()
    livre(c)
    assert c.post("/emprunts", json={"livre_id": 9, "membre_id": 1}).json()["detail"] == "livre introuvable"
    assert c.post("/emprunts", json={"livre_id": 1, "membre_id": 9}).json()["detail"] == "membre introuvable"


def test_plus_d_exemplaire_disponible():
    c = nouveau_client()
    livre(c, exemplaires=1)
    membre(c)
    membre(c, nom="Bob", email="bob@exemple.fr")
    assert c.post("/emprunts", json={"livre_id": 1, "membre_id": 1}).status_code == 201
    r = c.post("/emprunts", json={"livre_id": 1, "membre_id": 2})
    assert r.status_code == 409 and r.json()["detail"] == "aucun exemplaire disponible"


def test_limite_de_trois_emprunts():
    c = nouveau_client()
    membre(c)
    for i in range(4):
        livre(c, titre=f"T{i}")
    for i in range(1, 4):
        assert c.post("/emprunts", json={"livre_id": i, "membre_id": 1}).status_code == 201
    r = c.post("/emprunts", json={"livre_id": 4, "membre_id": 1})
    assert r.status_code == 409 and r.json()["detail"] == "limite d'emprunts atteinte"
    assert len(c.get("/membres/1/emprunts").json()) == 3


@pytest.mark.parametrize("jours, retard, penalite", [(0, 0, 0), (14, 0, 0), (15, 1, 0.5), (20, 6, 3.0)])
def test_retour_et_penalite(jours, retard, penalite):
    c = nouveau_client()
    livre(c)
    membre(c)
    c.post("/emprunts", json={"livre_id": 1, "membre_id": 1})
    r = c.post("/emprunts/1/retour", json={"jours": jours})
    assert r.status_code == 200
    assert r.json()["rendu"] is True
    assert r.json()["retard"] == retard and r.json()["penalite"] == pytest.approx(penalite)


def test_livre_rendu_de_nouveau_disponible():
    c = nouveau_client()
    livre(c, exemplaires=1)
    membre(c)
    c.post("/emprunts", json={"livre_id": 1, "membre_id": 1})
    c.post("/emprunts/1/retour", json={"jours": 3})
    assert c.get("/livres/1").json()["disponibles"] == 1
    assert c.post("/emprunts", json={"livre_id": 1, "membre_id": 1}).status_code == 201
    assert c.get("/membres/1/emprunts").json()[0]["id"] == 2


def test_retour_deja_rendu_ou_inconnu():
    c = nouveau_client()
    livre(c)
    membre(c)
    c.post("/emprunts", json={"livre_id": 1, "membre_id": 1})
    assert c.post("/emprunts/1/retour", json={"jours": 1}).status_code == 200
    assert c.post("/emprunts/1/retour", json={"jours": 1}).status_code == 409
    assert c.post("/emprunts/2/retour", json={"jours": 1}).status_code == 404
    assert c.post("/emprunts/1/retour", json={"jours": -1}).status_code == 422


def test_suppression_d_un_livre():
    c = nouveau_client()
    livre(c)
    membre(c)
    c.post("/emprunts", json={"livre_id": 1, "membre_id": 1})
    assert c.delete("/livres/1").status_code == 409
    c.post("/emprunts/1/retour", json={"jours": 1})
    assert c.delete("/livres/1").status_code == 204
    assert c.get("/livres/1").status_code == 404
    assert c.delete("/livres/1").status_code == 404


def test_emprunts_d_un_membre_inconnu():
    assert nouveau_client().get("/membres/1/emprunts").status_code == 404
