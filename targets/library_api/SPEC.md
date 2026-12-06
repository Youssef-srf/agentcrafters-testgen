# Service « bibliothèque » — spécification de l'API

Le module s'importe par `from solution import *`. `creer_app()` renvoie une application FastAPI NEUVE,
avec une base vide : chaque test crée la sienne avec `client = TestClient(creer_app())`
(`from fastapi.testclient import TestClient`). Les identifiants commencent à 1 et augmentent de 1
à chaque création, dans chaque table. Les corps sont en JSON. Un corps ou un paramètre invalide
(champ manquant, type faux, contrainte non respectée) donne 422. Les erreurs 404 et 409 renvoient
`{"detail": "<message>"}` avec le message indiqué.

Constantes : `MAX_EMPRUNTS = 3`, `DUREE_PRET = 14` (jours), `PENALITE_JOUR = 0.5` (euros).

## Livres

Un livre : `{"id", "titre", "auteur", "annee", "exemplaires", "disponibles"}`, où
`disponibles` = `exemplaires` moins le nombre d'emprunts EN COURS (non rendus) de ce livre.

- `POST /livres` — corps `{"titre", "auteur", "annee", "exemplaires"}` ; titre et auteur non vides,
  `0 <= annee <= 2100`, `exemplaires >= 1`. Réponse 201 : le livre créé (`disponibles` = `exemplaires`).
  409 `"livre déjà enregistré"` si un livre de même titre ET même auteur existe (comparaison exacte).
- `GET /livres?auteur=&limite=&decalage=` — 200 : liste des livres triés par id croissant.
  `auteur` (facultatif) : seulement les livres de cet auteur (égalité exacte).
  `limite` : nombre maximal de livres renvoyés (défaut 10, de 1 à 50).
  `decalage` : nombre de livres sautés au début de la liste (défaut 0, >= 0).
  Exemple : 5 livres d'ids 1 à 5, `limite=2&decalage=2` -> livres 3 et 4.
- `GET /livres/{id}` — 200 : le livre ; 404 `"livre introuvable"`.
- `DELETE /livres/{id}` — 204 sans corps ; 404 `"livre introuvable"` ;
  409 `"exemplaires encore empruntés"` si au moins un emprunt de ce livre est en cours.

## Membres

- `POST /membres` — corps `{"nom", "email"}` ; nom non vide, email de la forme `x@y` (aucun espace à l'intérieur ;
  des espaces au début ou à la fin sont tolérés).
  L'email est normalisé : espaces de début et de fin retirés, mis en minuscules.
  Réponse 201 : `{"id", "nom", "email"}` avec l'email normalisé.
  409 `"email déjà utilisé"` si un membre a déjà cet email normalisé (donc sans tenir compte de la casse).
- `GET /membres/{id}/emprunts` — 200 : les emprunts EN COURS du membre, triés par id ; 404 `"membre introuvable"`.

## Emprunts

Un emprunt : `{"id", "livre_id", "membre_id", "rendu", "penalite"}` (`rendu` booléen, `penalite` en euros).

- `POST /emprunts` — corps `{"livre_id", "membre_id"}`. Réponse 201 : l'emprunt (`rendu` faux, `penalite` 0).
  Contrôles, dans cet ordre : 404 `"livre introuvable"` ; 404 `"membre introuvable"` ;
  409 `"aucun exemplaire disponible"` si `disponibles` vaut 0 ;
  409 `"limite d'emprunts atteinte"` si le membre a déjà `MAX_EMPRUNTS` (3) emprunts en cours
  (le 4e est refusé ; après un retour, il peut de nouveau emprunter).
- `POST /emprunts/{id}/retour` — corps `{"jours"}` (durée du prêt, entier >= 0).
  Retard = `max(0, jours - DUREE_PRET)` ; pénalité = retard x `PENALITE_JOUR`.
  Exemples : 14 jours -> retard 0, pénalité 0 ; 15 jours -> retard 1, pénalité 0.5 ; 20 jours -> 6 et 3.0.
  Réponse 200 : l'emprunt avec `rendu` vrai, sa `penalite`, et le champ `retard`.
  404 `"emprunt introuvable"` ; 409 `"emprunt déjà rendu"`. Un livre rendu redevient disponible.
