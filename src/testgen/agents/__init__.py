"""Agents des configurations D et E.

| Agent       | LLM ?            | Sortie                                    |
| superviseur | oui, 1 fois/tour | Plan (registre fermé)                     |
| analyste    | oui              | ListeIntentions (TestIntent)              |
| generateur  | oui              | SuiteGeneree (un GeneratedTest/intention) |
| executeur   | non              | ExecReport                                |
| critique    | oui, 1 test/appel| Rubric (test qui passe) / Repair (échec)  |
"""
