"""Tests de l'étape 4 : llm.py et tracing.py (faux fournisseur, sauf le test `reseau`)."""

import pytest
from pydantic import BaseModel, Field

from testgen import config, llm
from testgen.tracing import lire_traces, trace_vers


class Reponse(BaseModel):
    nom: str
    valeurs: list[int] = Field(min_length=1)


@pytest.fixture(autouse=True)
def isolement(tmp_path, monkeypatch):
    """Cache et traces dans un dossier temporaire ; aucune attente réelle."""
    monkeypatch.setattr(config, "DOSSIER_CACHE", tmp_path / "cache")
    monkeypatch.setattr(llm.time, "sleep", lambda s: None)
    monkeypatch.setenv("TESTGEN_FOURNISSEUR", "gemini")
    with trace_vers(tmp_path / "trace.jsonl") as chemin:
        yield chemin


class FauxGemini:
    """Renvoie successivement les réponses prévues (texte, ou exception)."""

    def __init__(self, *reponses):
        self.reponses = list(reponses)
        self.conversations = []

    def __call__(self, modele, systeme, conversation, schema, temperature):
        self.conversations.append(conversation)
        r = self.reponses.pop(0)
        if isinstance(r, Exception):
            raise r
        return r, {"entree": 10, "sortie": 5, "reflexion": 0, "total": 15}


VALIDE = '{"nom": "a", "valeurs": [1]}'
INVALIDE = '{"nom": "a", "valeurs": []}'


def appeler(**kw):
    return llm.appeler_structure("generateur", "consigne", Reponse, modele="modele-test", **kw)


def test_sortie_valide_du_premier_coup(monkeypatch, isolement):
    faux = FauxGemini(VALIDE)
    monkeypatch.setattr(llm, "_gemini", faux)
    assert appeler() == Reponse(nom="a", valeurs=[1])
    traces = lire_traces(isolement)
    assert len(traces) == 1
    t = traces[0]
    for champ in ("horodatage", "agent", "entree", "sortie_brute", "modele", "jetons"):
        assert champ in t
    assert t["agent"] == "generateur" and t["jetons"]["total"] == 15 and t["valide"]


def test_erreur_de_validation_exacte_renvoyee_au_modele(monkeypatch):
    faux = FauxGemini(INVALIDE, VALIDE)
    monkeypatch.setattr(llm, "_gemini", faux)
    assert appeler().valeurs == [1]
    relance = faux.conversations[1]
    assert [m["role"] for m in relance] == ["user", "model", "user"]
    assert relance[1]["texte"] == INVALIDE
    assert "valeurs" in relance[2]["texte"] and "too_short" in relance[2]["texte"]


def test_deux_relances_au_plus(monkeypatch):
    faux = FauxGemini(INVALIDE, "pas du json", INVALIDE, VALIDE)
    monkeypatch.setattr(llm, "_gemini", faux)
    with pytest.raises(llm.ErreurSortieLLM):
        appeler()
    assert len(faux.conversations) == 3  # 1 essai + 2 relances


def test_cache_une_relance_ne_coute_rien(monkeypatch, isolement):
    faux = FauxGemini(VALIDE)
    monkeypatch.setattr(llm, "_gemini", faux)
    appeler()
    assert appeler() == Reponse(nom="a", valeurs=[1])  # FauxGemini n'a plus de réponse : cache obligatoire
    assert [t["cache"] for t in lire_traces(isolement)] == [False, True]


def test_cache_seul_rejoue_le_cache_et_n_appelle_jamais_l_api(monkeypatch):
    monkeypatch.setattr(llm, "_gemini", FauxGemini(VALIDE))
    appeler()                                          # la réponse entre dans le cache
    monkeypatch.setenv("TESTGEN_CACHE_SEUL", "1")
    jamais = FauxGemini()                              # toute requête à l'API échouerait (liste vide)
    monkeypatch.setattr(llm, "_gemini", jamais)
    assert appeler() == Reponse(nom="a", valeurs=[1])  # rejoué depuis le cache
    with pytest.raises(llm.ReponseAbsenteDuCache, match="absente du cache"):
        appeler(repetition=7)                          # autre empreinte : absente, et pas d'appel
    assert jamais.conversations == []
    assert not issubclass(llm.ReponseAbsenteDuCache, llm.ErreurSortieLLM)   # aucun agent ne l'attrape


def test_repetition_distincte_ne_touche_pas_le_cache(monkeypatch):
    faux = FauxGemini(VALIDE, '{"nom": "b", "valeurs": [2]}')
    monkeypatch.setattr(llm, "_gemini", faux)
    assert appeler(repetition=0).nom == "a"
    assert appeler(repetition=1).nom == "b"


def test_attente_exponentielle_sur_429(monkeypatch, isolement):
    attentes = []
    monkeypatch.setattr(llm.time, "sleep", attentes.append)
    faux = FauxGemini(llm.ErreurAPI(429, "quota"), llm.ErreurAPI(503, "surcharge"), VALIDE)
    monkeypatch.setattr(llm, "_gemini", faux)
    assert appeler().nom == "a"
    assert len(attentes) == 2 and 4 <= attentes[0] < 5 and 8 <= attentes[1] < 9
    assert [t["type"] for t in lire_traces(isolement)] == ["attente", "attente", "llm"]


def test_erreur_non_reessayable_remonte(monkeypatch):
    monkeypatch.setattr(llm, "_gemini", FauxGemini(llm.ErreurAPI(400, "requête invalide")))
    with pytest.raises(llm.ErreurAPI):
        appeler()


def test_budget_compte_chaque_requete(monkeypatch):
    monkeypatch.setattr(llm, "_gemini", FauxGemini(INVALIDE, VALIDE, VALIDE))
    budget = llm.Budget(max_appels=3)
    appeler(budget=budget)
    assert budget.appels == 2 and budget.jetons_entree == 20 and budget.par_agent == {"generateur": 2}
    appeler(budget=budget, repetition=1)
    with pytest.raises(llm.BudgetEpuise):
        appeler(budget=budget, repetition=2)


def test_la_cle_api_n_apparait_jamais_dans_les_traces(monkeypatch, isolement):
    monkeypatch.setenv("GEMINI_API_KEY", "CLE-SECRETE-123")
    monkeypatch.setattr(llm, "_gemini", FauxGemini('{"nom": "CLE-SECRETE-123", "valeurs": [1]}'))
    appeler()
    assert "CLE-SECRETE-123" not in isolement.read_text(encoding="utf-8")


@pytest.mark.reseau
def test_appel_reel_gemini(monkeypatch):
    if not config.gemini_api_key():
        pytest.skip("GEMINI_API_KEY absente")
    r = llm.appeler_structure(
        "generateur", "Renvoie nom='essai' et la liste des trois premiers nombres premiers.", Reponse,
    )
    assert r.valeurs == [2, 3, 5]


def test_bloc_markdown_autour_du_json_accepte(monkeypatch):
    monkeypatch.setattr(llm, "_gemini", FauxGemini("```json\n" + VALIDE + "\n```"))
    assert appeler().nom == "a"


def test_schema_dans_le_prompt_si_pas_de_schema_natif(monkeypatch):
    faux = FauxGemini(VALIDE)
    monkeypatch.setattr(llm, "_gemini", faux)
    appeler()  # "modele-test" n'a pas de schéma natif
    assert "Réponds UNIQUEMENT avec un objet JSON" in faux.conversations[0][0]["texte"]


def test_modele_deduit_de_l_agent_et_du_profil(monkeypatch):
    monkeypatch.setenv("TESTGEN_PROFIL", "gemma")
    assert config.modele_pour("generateur") == "gemma-4-31b-it"
    assert config.modele_pour("critique") == "gemma-4-31b-it"
    monkeypatch.setenv("TESTGEN_PROFIL", "gemma-26b")
    assert config.modele_pour("generateur") == "gemma-4-26b-a4b-it"
    monkeypatch.setenv("TESTGEN_PROFIL", "flash-lite")
    assert config.modele_pour("generateur") == "gemini-3.5-flash-lite"
    monkeypatch.setenv("TESTGEN_PROFIL", "inconnu")
    with pytest.raises(ValueError):
        config.modele_pour("generateur")


def test_un_seul_limiteur_partage_par_tous_les_agents(monkeypatch):
    from testgen import debit
    monkeypatch.setenv("TESTGEN_PROFIL", "gemma")
    limiteurs = {id(debit.limiteur(config.modele_pour(a))) for a in ("generateur", "superviseur", "analyste", "critique")}
    assert len(limiteurs) == 1  # quotas du 31B partagés entre les quatre agents


def test_extraire_json_retire_une_cloture_isolee():
    """Cas réel de Gemma 4 (campagne dev) : JSON valide suivi d'une clôture ``` sans ouverture."""
    from testgen.llm import extraire_json
    assert extraire_json('{"a": 1}\n```') == '{"a": 1}'
    assert extraire_json('```json\n{"a": 1}') == '{"a": 1}'
    assert extraire_json('Voici :\n```json\n{"a": 1}\n```\nFin.') == '{"a": 1}'
    assert extraire_json('{"code": "x = 1"}') == '{"code": "x = 1"}'


def test_relance_courte_prompt_initial_derniere_reponse_et_erreur(monkeypatch):
    """La 2e relance ne contient pas la 1re réponse fautive : 3 messages, jamais plus."""
    faux = FauxGemini(INVALIDE, "pas du json", VALIDE)
    monkeypatch.setattr(llm, "_gemini", faux)
    assert appeler().valeurs == [1]
    deuxieme = faux.conversations[2]
    assert [m["role"] for m in deuxieme] == ["user", "model", "user"]
    assert deuxieme[0] == faux.conversations[0][0] and deuxieme[1]["texte"] == "pas du json"
