"""Client du serveur MCP « testlab » : le seul chemin de l'orchestrateur vers le code (règle 3).

Le SDK MCP est asynchrone, l'orchestrateur (LangGraph, fils de campagne) est
synchrone. Le client vit donc dans une boucle asyncio dédiée, dans son propre
fil : la connexion est ouverte ET fermée dans la même tâche (exigence d'anyio),
et chaque appel y est soumis par run_coroutine_threadsafe. Plusieurs fils
peuvent appeler en même temps : le serveur exécute les tools dans des threads.

Par défaut, le serveur est lancé comme sous-processus (transport stdio) : les
conteneurs sont donc créés par le SERVEUR, jamais par l'orchestrateur.
Règle 9 : chaque appel d'outil écrit une ligne de trace.
"""

import asyncio
import atexit
import os
import sys
import threading
import time
from typing import Any

from mcp import Client
from mcp.client.stdio import StdioServerParameters

from testgen import config
from testgen.execution import RapportSuite
from testgen.mutation import Mutant, ResultatMutation
from testgen.schemas import GeneratedTest
from testgen.tasks import Tache
from testgen.tracing import tracer

DELAI_APPEL_S = 1800      # une analyse de mutation peut demander plusieurs conteneurs
DELAI_DEMARRAGE_S = 180


class ErreurOutil(Exception):
    """Le serveur a renvoyé une erreur (is_error) pour un appel d'outil."""


# Le SDK ne transmet au serveur que quelques variables sûres (PATH...) : aucun secret, en particulier pas
# GEMINI_API_KEY (le serveur n'appelle jamais le LLM). On y ajoute seulement le mode hors ligne de
# Hugging Face et la verbosité, pour que le serveur lise HumanEvalPack depuis le cache local (démo).
VARIABLES_TRANSMISES = ("HF_HUB_OFFLINE", "HF_DATASETS_OFFLINE", "HF_HUB_VERBOSITY", "DATASETS_VERBOSITY",
                        "PYTHONWARNINGS")


def parametres_stdio() -> StdioServerParameters:
    env = {"PYTHONUTF8": "1", **{k: os.environ[k] for k in VARIABLES_TRANSMISES if k in os.environ}}
    return StdioServerParameters(
        command=sys.executable, args=["-m", "testgen.mcp_server.server"], cwd=str(config.RACINE), env=env,
    )


class ClientTestlab:
    """Connexion synchrone au serveur testlab (stdio par défaut, ou un MCPServer en mémoire)."""

    def __init__(self, serveur: Any = None):
        self._cible = serveur if serveur is not None else parametres_stdio()
        self._boucle = asyncio.new_event_loop()
        self._fil = threading.Thread(target=self._boucle.run_forever, name="client-testlab", daemon=True)
        self._ouvert = threading.Event()
        self._erreur_demarrage: BaseException | None = None
        self._client: Client | None = None
        self._vie = None
        self._fin: asyncio.Event | None = None

    async def _vivre(self) -> None:
        self._fin = asyncio.Event()
        try:
            async with Client(self._cible) as client:
                self._client = client
                self._ouvert.set()
                await self._fin.wait()
        except BaseException as exc:  # noqa: BLE001 — remonté à demarrer()
            self._erreur_demarrage = exc
            self._ouvert.set()

    def demarrer(self) -> "ClientTestlab":
        self._fil.start()
        self._vie = asyncio.run_coroutine_threadsafe(self._vivre(), self._boucle)
        if not self._ouvert.wait(DELAI_DEMARRAGE_S) or self._client is None:
            raise RuntimeError(f"serveur testlab injoignable : {self._erreur_demarrage!r}")
        return self

    def fermer(self) -> None:
        if self._fin is not None and self._vie is not None:
            self._boucle.call_soon_threadsafe(self._fin.set)
            try:
                self._vie.result(timeout=30)
            except Exception:  # noqa: BLE001 — fermeture au mieux
                pass
        self._boucle.call_soon_threadsafe(self._boucle.stop)

    def _executer(self, coroutine):
        return asyncio.run_coroutine_threadsafe(coroutine, self._boucle).result(timeout=DELAI_APPEL_S)

    def appeler(self, outil: str, arguments: dict, agent: str = "executeur") -> dict:
        """tools/call ; renvoie le résultat structuré ou lève ErreurOutil."""
        debut = time.monotonic()
        r = self._executer(self._client.call_tool(outil, arguments))
        texte = " ".join(getattr(c, "text", "") for c in r.content)
        tracer(agent, "outil", entree={"outil": outil, "arguments": arguments},
               sortie_brute=r.structured_content if not r.is_error else texte,
               erreur=r.is_error, duree_s=round(time.monotonic() - debut, 2))
        if r.is_error:
            raise ErreurOutil(f"{outil} : {texte}")
        return r.structured_content

    def lire(self, uri: str) -> str:
        r = self._executer(self._client.read_resource(uri))
        return r.contents[0].text

    def prompt(self, nom: str, arguments: dict[str, str]) -> str:
        r = self._executer(self._client.get_prompt(nom, arguments))
        return r.messages[0].content.text

    def lister_outils(self) -> list[str]:
        return [t.name for t in self._executer(self._client.list_tools()).tools]


# --- Client partagé du processus -----------------------------------------------------------
_client: ClientTestlab | None = None
_verrou = threading.Lock()


def client() -> ClientTestlab:
    """Client unique du processus, démarré au premier appel (serveur stdio)."""
    global _client
    with _verrou:
        if _client is None:
            _client = ClientTestlab().demarrer()
            atexit.register(_client.fermer)
        return _client


def utiliser(nouveau: ClientTestlab | None) -> None:
    """Remplace le client partagé (tests : serveur en mémoire)."""
    global _client
    with _verrou:
        _client = nouveau


def _tests(tests: list[GeneratedTest]) -> list[dict]:
    return [t.model_dump() for t in tests]


# --- Opérations utilisées par l'orchestrateur ------------------------------------------------
def executer_suite(tache: Tache, tests: list[GeneratedTest], *, mutation: bool = True,
                   agent: str = "executeur") -> RapportSuite:
    """Même résultat que execution.executer_suite, mais exécuté par le serveur (tools run_tests, run_mutants)."""
    if not tests:
        return RapportSuite()
    r = client().appeler("run_tests", {"task_id": tache.task_id, "tests": _tests(tests)}, agent)
    rapport = RapportSuite.model_validate(r["rapport"])
    if mutation and rapport.valides:
        valides = [t for t in tests if t.nom in rapport.valides]
        m = client().appeler("run_mutants", {"task_id": tache.task_id, "tests": _tests(valides)}, agent)
        rapport.mutation = ResultatMutation(mutants=[Mutant(**x) for x in m["mutants"]], tueurs=m["tueurs"])
    return rapport
