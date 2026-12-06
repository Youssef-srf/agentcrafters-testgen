"""Découpage dev/test de HumanEvalPack (Python), graine 42 : 40 dev, 60 test.

Les 64 tâches restantes ne sont pas utilisées. Le résultat est écrit dans
eval/split.json et versionné : le découpage ne change plus jamais.
Usage : uv run python -m eval.split
"""

import json
import random

from testgen import config


def decouper(graine: int = config.GRAINE_SPLIT) -> dict[str, list[str]]:
    ids = [f"HumanEval_{i}" for i in range(config.NB_TACHES_HUMANEVAL)]
    tirage = random.Random(graine).sample(ids, config.TAILLE_DEV + config.TAILLE_TEST)
    ordre = lambda t: int(t.split("_")[1])  # noqa: E731
    return {
        "graine": graine,
        "dev": sorted(tirage[: config.TAILLE_DEV], key=ordre),
        "test": sorted(tirage[config.TAILLE_DEV:], key=ordre),
    }


if __name__ == "__main__":
    split = decouper()
    config.FICHIER_SPLIT.write_text(json.dumps(split, indent=2) + "\n", encoding="utf-8")
    print(f"{len(split['dev'])} dev, {len(split['test'])} test -> {config.FICHIER_SPLIT}")
