"""Bilan des incidents de l'API (503, temps perdu) calculé à partir des traces."""

import json

from eval.incidents import incidents_trace


def ecrire(chemin, traces):
    chemin.write_text("\n".join(json.dumps(t) for t in traces) + "\n", encoding="utf-8")


def test_appel_reessaye_puis_abandonne(tmp_path):
    f = tmp_path / "t.jsonl"
    ecrire(f, [
        # appel 1 : deux 503 (essais de 1 s, attentes 4 et 8 s), puis succès
        {"horodatage": "2026-12-06T12:00:01+00:00", "type": "attente", "entree": {"code": 503}, "attente_s": 4.0},
        {"horodatage": "2026-12-06T12:00:06+00:00", "type": "attente", "entree": {"code": 503}, "attente_s": 8.0},
        {"horodatage": "2026-12-06T12:00:24+00:00", "type": "llm", "entree": {}, "duree_s": 24.0},
        # appel 2 : un 504, puis aucune réponse (campagne interrompue)
        {"horodatage": "2026-12-06T12:01:00+00:00", "type": "attente", "entree": {"code": 504}, "attente_s": 16.0},
    ])
    b = incidents_trace(f)
    assert b["codes"] == {"503": 2, "504": 1}
    assert b["appels_reels"] == 1 and b["appels_touches"] == 1 and b["appels_abandonnes"] == 1
    assert b["temps_perdu_s"] == 14.0 + 16.0   # début à 12:00:00, fin de la 2e attente à 12:00:14 ; + 16 s abandonnés
    assert b["duree_appels_s"] == 24.0 + 16.0
