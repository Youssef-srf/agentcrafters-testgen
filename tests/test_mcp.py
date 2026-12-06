"""Tests de l'étape 7 : serveur MCP testlab et client (aucun appel LLM réel)."""

import asyncio

import pytest
from mcp import Client

from testgen import configurations, mcp_client, sandbox
from testgen.mcp_server.server import serveur
from testgen.schemas import GeneratedTest, SuiteGeneree
from testgen.tasks import charger_tache
from testgen.tracing import lire_traces, trace_vers

JUSTE = GeneratedTest(nom="test_proches", intention="i",
                      code="def test_proches():\n    assert has_close_elements([1.0, 1.1], 0.5) is True\n")
FAUX = GeneratedTest(nom="test_faux", intention="i",
                     code="def test_faux():\n    assert has_close_elements([1.0, 1.1], 0.5) is False\n")


def en_memoire(coroutine):
    async def principal():
        async with Client(serveur) as c:
            return await coroutine(c)
    return asyncio.run(principal())


# --- Ce que le serveur expose ----------------------------------------------------------------
def test_tools_resources_prompts_exposes():
    async def lister(c):
        return ({t.name for t in (await c.list_tools()).tools},
                {r.uri_template for r in (await c.list_resource_templates()).resource_templates},
                {r.uri for r in (await c.list_resources()).resources},
                {p.name for p in (await c.list_prompts()).prompts})
    outils, modeles, ressources, prompts = en_memoire(lister)
    assert outils == {"get_coverage_gaps", "run_tests", "run_mutants"}
    assert modeles == {"source://{task_id}", "spec://{task_id}"}   # règle 7 : rien d'autre
    assert ressources == set()
    assert prompts == {"generer_tests", "critiquer_test"}


def test_resources_source_et_spec():
    tache = charger_tache("HumanEval_0")

    async def lire(c):
        return ((await c.read_resource("source://HumanEval_0")).contents[0].text,
                (await c.read_resource("spec://HumanEval_0")).contents[0].text)
    source, spec = en_memoire(lire)
    assert source == tache.source and spec == tache.spec


def test_schemas_des_tools_sans_solution_buggee():
    async def schemas(c):
        return [(t.name, str(t.input_schema), str(t.output_schema)) for t in (await c.list_tools()).tools]
    for nom, entree, sortie in en_memoire(schemas):
        assert "bug" not in (entree + sortie).lower(), nom


def test_prompt_generer_tests():
    async def prompt(c):
        return (await c.get_prompt("generer_tests", {"task_id": "HumanEval_0"})).messages[0].content.text
    assert "has_close_elements" in en_memoire(prompt)


# --- Client stdio : tout passe par tools/call (règle 3) -----------------------------------------
@pytest.mark.docker
def test_tache_inconnue_renvoie_une_erreur_outil():
    with pytest.raises(mcp_client.ErreurOutil, match="inconnue"):
        mcp_client.client().appeler("run_mutants", {"task_id": "HumanEval_999"})


@pytest.mark.docker
def test_l_orchestrateur_ne_lance_aucun_conteneur(monkeypatch, tmp_path):
    def interdit(*args, **kwargs):
        raise AssertionError("conteneur lancé par l'orchestrateur : interdit à partir de l'étape 7")

    monkeypatch.setattr(sandbox, "_executer_conteneur", interdit)  # dans CE processus seulement

    def generateur(tache, budget, repetition):
        budget.consommer("generateur")
        return SuiteGeneree(tests=[JUSTE, FAUX])

    monkeypatch.setattr(configurations, "generer_initial", generateur)
    with trace_vers(tmp_path / "trace.jsonl") as chemin:
        res = configurations.configuration_B(charger_tache("HumanEval_0"))
    assert [t.nom for t in res.tests] == ["test_proches"] and res.score_mutation > 0
    outils = [t["entree"]["outil"] for t in lire_traces(chemin) if t["type"] == "outil"]
    assert outils == ["run_tests", "run_mutants"]  # une ligne de trace par appel d'outil (règle 9)
