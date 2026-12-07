"""Appels LLM : sortie JSON validée par pydantic, relances, cache, jetons, débit, backoff.

Règle 1 : le LLM ne produit que du texte ; ce module ne l'exécute jamais.
Règle 4 : toute sortie est validée par un modèle pydantic. En cas de
ValidationError, l'erreur EXACTE est renvoyée au modèle, 2 fois au plus.
Règle 9 : chaque requête produit une ligne de trace.

Modèle : déduit de l'agent et du profil actif (config.modele_pour).
JSON : si le modèle accepte un schéma natif (response_json_schema), on l'utilise ;
sinon le schéma est écrit dans le prompt. Dans les deux cas la validation
pydantic et les relances s'appliquent.
Débit : chaque essai passe par le limiteur du modèle (requêtes/min, jetons
d'entrée/min, requêtes/jour) ; les 429/5xx déclenchent une attente exponentielle.
Cache : la réponse est stockée dans SQLite sous l'empreinte de la requête
(fournisseur, modèle, consignes, conversation, schéma, température, répétition).
Une relance identique ne coûte rien et ne consomme pas de quota.
"""

import hashlib
import json
import os
import random
import re
import sqlite3
import threading
import time
from dataclasses import dataclass, field
from typing import TypeVar

import httpx
from pydantic import BaseModel, ValidationError

from testgen import config, debit
from testgen.tracing import tracer

T = TypeVar("T", bound=BaseModel)

CODES_A_REESSAYER = {429, 500, 503, 504}
MAX_ESSAIS_API = 14         # attentes 4, 8, 16, 32 puis 64 s (+ aléa) : ~13 min au pire (503 en rafales sur Gemma)
ATTENTE_BASE_S = 4.0
ATTENTE_MAX_S = 64.0
DELAI_HTTP_S = 120          # délai maximal d'une requête HTTP au fournisseur


class ErreurSortieLLM(Exception):
    """Sortie toujours invalide après les relances autorisées."""


class BudgetEpuise(Exception):
    """Plus d'appel LLM autorisé pour cette tâche (règle 6)."""


class ReponseAbsenteDuCache(Exception):
    """Mode cache seul (démo) : la réponse n'est pas en cache, et l'API ne doit pas être appelée.
    Volontairement PAS une ErreurSortieLLM : aucun agent ne l'attrape, l'unité s'arrête."""


def cache_seul() -> bool:
    """TESTGEN_CACHE_SEUL=1 : rejouer uniquement depuis le cache, sans aucun appel réseau (démo)."""
    return os.environ.get("TESTGEN_CACHE_SEUL", "") not in ("", "0")


class ErreurAPI(Exception):
    def __init__(self, code: int, message: str):
        super().__init__(f"{code} : {message}")
        self.code = code


@dataclass
class Budget:
    """Compteur d'appels LLM et de jetons d'une tâche. Chaque requête compte, relances comprises."""
    max_appels: int = config.MAX_APPELS_LLM
    appels: int = 0
    jetons_entree: int = 0
    jetons_sortie: int = 0
    par_agent: dict[str, int] = field(default_factory=dict)

    def consommer(self, agent: str) -> None:
        if self.appels >= self.max_appels:
            raise BudgetEpuise(f"{self.appels} appels LLM déjà faits (max {self.max_appels})")
        self.appels += 1
        self.par_agent[agent] = self.par_agent.get(agent, 0) + 1

    @property
    def restants(self) -> int:
        return self.max_appels - self.appels


# --- Cache SQLite -------------------------------------------------------------
_verrou_cache = threading.Lock()


def _connexion() -> sqlite3.Connection:
    config.DOSSIER_CACHE.mkdir(exist_ok=True)
    cnx = sqlite3.connect(config.DOSSIER_CACHE / "llm_cache.sqlite", check_same_thread=False)
    cnx.execute("CREATE TABLE IF NOT EXISTS cache (cle TEXT PRIMARY KEY, texte TEXT, jetons TEXT)")
    return cnx


def _cache_lire(cle: str) -> tuple[str, dict] | None:
    with _verrou_cache, _connexion() as cnx:
        ligne = cnx.execute("SELECT texte, jetons FROM cache WHERE cle = ?", (cle,)).fetchone()
    return (ligne[0], json.loads(ligne[1])) if ligne else None


def _cache_ecrire(cle: str, texte: str, jetons: dict) -> None:
    with _verrou_cache, _connexion() as cnx:
        cnx.execute("INSERT OR REPLACE INTO cache VALUES (?, ?, ?)", (cle, texte, json.dumps(jetons)))


def fournisseur() -> str:
    """'gemini' (défaut : API Google, modèles Gemma et Gemini) ou 'ollama' (développement sans quota)."""
    return os.environ.get("TESTGEN_FOURNISSEUR", "gemini")


def schema_natif(modele: str) -> bool:
    limite = config.LIMITES.get(modele)
    return limite.schema_natif if limite else False


def consigne_schema(schema: dict) -> str:
    """Consigne ajoutée au prompt quand le modèle n'accepte pas de schéma natif."""
    return ("\n\nRéponds UNIQUEMENT avec un objet JSON conforme à ce schéma JSON, sans texte autour :\n"
            + json.dumps(schema, ensure_ascii=False))


def extraire_json(texte: str) -> str:
    """Retire un éventuel bloc ```json ... ``` autour de la réponse.

    Gemma 4 ferme parfois son JSON par une clôture ``` isolée, sans ouverture (15 des 22 sorties
    refusées de la campagne dev A/B/C) : une clôture seule en début ou en fin est retirée aussi.
    """
    bloc = re.search(r"```(?:json)?\s*(.*?)```", texte, re.DOTALL)
    if bloc:
        return bloc.group(1).strip()
    texte = re.sub(r"^\s*```(?:json)?", "", texte)
    return re.sub(r"```\s*$", "", texte).strip()


# --- Backends -------------------------------------------------------------------
_client_gemini = None
_verrou_client = threading.Lock()


def _client():
    """Client Gemini unique, créé une seule fois même si plusieurs fils démarrent en même temps.

    Sans verrou, chaque fil créait son client ; les clients écrasés étaient détruits
    par le ramasse-miettes, ce qui fermait la connexion d'un autre fil
    (« Cannot send a request, as the client has been closed »).
    """
    global _client_gemini
    from google import genai
    from google.genai import types

    with _verrou_client:
        if _client_gemini is None:
            if not config.gemini_api_key():
                raise RuntimeError("GEMINI_API_KEY absente (variable d'environnement ou .env)")
            # Sans délai explicite, une requête peut rester bloquée indéfiniment (constaté après un 503).
            _client_gemini = genai.Client(api_key=config.gemini_api_key(),
                                          http_options=types.HttpOptions(timeout=DELAI_HTTP_S * 1000))
        return _client_gemini


def _gemini(modele: str, systeme: str | None, conversation: list[dict], schema: dict,
            temperature: float) -> tuple[str, dict]:
    from google.genai import errors, types

    client = _client()
    options = dict(system_instruction=systeme, temperature=temperature, response_mime_type="application/json")
    if schema_natif(modele):
        options["response_json_schema"] = schema
    try:
        r = client.models.generate_content(
            model=modele,
            contents=[types.Content(role=m["role"], parts=[types.Part(text=m["texte"])]) for m in conversation],
            config=types.GenerateContentConfig(**options),
        )
    except errors.APIError as exc:
        raise ErreurAPI(exc.code, str(exc.message)[:300]) from exc
    except httpx.TransportError as exc:  # délai dépassé, connexion coupée : traité comme un 504
        raise ErreurAPI(504, f"{type(exc).__name__} : {exc}"[:300]) from exc
    u = r.usage_metadata
    jetons = {
        "entree": u.prompt_token_count or 0,
        "sortie": u.candidates_token_count or 0,
        "reflexion": u.thoughts_token_count or 0,
        "total": u.total_token_count or 0,
    }
    return r.text or "", jetons


def _ollama(modele: str, systeme: str | None, conversation: list[dict], schema: dict,
            temperature: float) -> tuple[str, dict]:
    messages = ([{"role": "system", "content": systeme}] if systeme else []) + [
        {"role": "assistant" if m["role"] == "model" else "user", "content": m["texte"]} for m in conversation
    ]
    r = httpx.post(
        "http://localhost:11434/api/chat",
        json={"model": config.MODELE_SECOURS_OLLAMA, "messages": messages, "format": schema,
              "stream": False, "options": {"temperature": temperature}},
        timeout=300,
    )
    if r.status_code != 200:
        raise ErreurAPI(r.status_code, r.text[:300])
    d = r.json()
    e, s = d.get("prompt_eval_count", 0), d.get("eval_count", 0)
    return d["message"]["content"], {"entree": e, "sortie": s, "reflexion": 0, "total": e + s}


def _appeler_api(agent: str, modele: str, systeme: str | None, conversation: list[dict], schema: dict,
                 temperature: float) -> tuple[str, dict]:
    """Une requête au fournisseur : limiteur de débit, puis attente exponentielle sur 429 / 5xx."""
    backend = _ollama if fournisseur() == "ollama" else _gemini
    lim = debit.limiteur(modele) if backend is _gemini else None
    estimation = debit.estimer_jetons((systeme or "") + "".join(m["texte"] for m in conversation))
    for essai in range(MAX_ESSAIS_API):
        reservation = None
        if lim is not None:
            reservation, attente_debit = lim.acquerir(estimation)
            if attente_debit > 1:
                tracer(agent, "attente_debit", {"jetons_estimes": estimation}, None,
                       modele=modele, attente_s=round(attente_debit, 1))
        debut_essai = time.monotonic()
        try:
            texte, jetons = backend(modele, systeme, conversation, schema, temperature)
            if reservation is not None:
                lim.corriger(reservation, jetons["entree"] or estimation)
            return texte, jetons
        except ErreurAPI as exc:
            if exc.code not in CODES_A_REESSAYER or essai == MAX_ESSAIS_API - 1:
                raise
            attente = min(ATTENTE_BASE_S * 2 ** essai, ATTENTE_MAX_S) + random.uniform(0, 1)
            tracer(agent, "attente", {"code": exc.code}, str(exc), modele=modele,
                   essai=essai, attente_s=round(attente, 1), duree_essai_s=round(time.monotonic() - debut_essai, 2))
            time.sleep(attente)
    raise AssertionError("inatteignable")


# --- Point d'entrée -------------------------------------------------------------
def _cle(modele, systeme, conversation, schema, temperature, repetition) -> str:
    brut = json.dumps([fournisseur(), modele, systeme, conversation, schema, temperature, repetition],
                      ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(brut.encode("utf-8")).hexdigest()


def message_erreur_validation(erreur: ValidationError) -> str:
    return (
        "Ta réponse précédente ne respecte pas le schéma JSON demandé. "
        f"Erreur de validation exacte :\n{erreur}\n"
        "Renvoie uniquement l'objet JSON corrigé, conforme au schéma."
    )


def appeler_structure(
    agent: str,
    prompt: str,
    schema: type[T],
    *,
    modele: str | None = None,
    systeme: str | None = None,
    temperature: float = 0.2,
    budget: Budget | None = None,
    repetition: int = 0,
) -> T:
    """Demande au LLM un objet conforme à `schema` et le renvoie validé.

    `modele` : par défaut, celui de l'agent dans le profil actif.
    Jusqu'à 1 + MAX_RELANCES_VALIDATION requêtes : à chaque ValidationError, on renvoie le prompt
    initial, la DERNIÈRE réponse fautive et son erreur exacte (pas tout l'historique).
    """
    if fournisseur() == "ollama":
        modele = config.MODELE_SECOURS_OLLAMA
    else:
        modele = modele or config.modele_pour(agent)
    schema_json = schema.model_json_schema()
    premier = prompt if schema_natif(modele) or fournisseur() == "ollama" else prompt + consigne_schema(schema_json)
    conversation = [{"role": "user", "texte": premier}]

    for tentative in range(1 + config.MAX_RELANCES_VALIDATION):
        if budget is not None:
            budget.consommer(agent)
        cle = _cle(modele, systeme, conversation, schema_json, temperature, repetition)
        en_cache = _cache_lire(cle)
        debut = time.monotonic()
        if en_cache:
            texte, jetons = en_cache
        elif cache_seul():
            raise ReponseAbsenteDuCache(
                f"{agent} (tentative {tentative + 1}, répétition {repetition}) : réponse absente du cache "
                ".cache/llm_cache.sqlite ; "
                "mode cache seul (TESTGEN_CACHE_SEUL=1), l'API n'est pas appelée")
        else:
            texte, jetons = _appeler_api(agent, modele, systeme, conversation, schema_json, temperature)
            _cache_ecrire(cle, texte, jetons)
        if budget is not None:
            budget.jetons_entree += jetons.get("entree", 0)
            budget.jetons_sortie += jetons.get("sortie", 0) + jetons.get("reflexion", 0)

        try:
            objet = schema.model_validate_json(extraire_json(texte))
            erreur = None
        except ValidationError as exc:
            objet, erreur = None, exc

        tracer(
            agent, "llm",
            entree={"systeme": systeme, "conversation": conversation, "schema": schema.__name__},
            sortie_brute=texte, modele=modele, jetons=jetons,
            profil=config.profil_actif(), cache=bool(en_cache), tentative=tentative, repetition=repetition,
            valide=erreur is None, erreur_validation=str(erreur) if erreur else None,
            duree_s=round(time.monotonic() - debut, 2),
        )
        if erreur is None:
            return objet
        # Relance COURTE : prompt initial + dernière réponse fautive + son erreur, jamais tout l'historique.
        # Les conversations qui s'allongeaient finissaient en 504 répétés (dev : HumanEval_28 et _56).
        # La 1re relance est identique à l'ancienne (même empreinte : le cache reste valable).
        conversation = [
            {"role": "user", "texte": premier},
            {"role": "model", "texte": texte},
            {"role": "user", "texte": message_erreur_validation(erreur)},
        ]

    raise ErreurSortieLLM(f"{agent} : sortie invalide après {config.MAX_RELANCES_VALIDATION} relances : {erreur}")
