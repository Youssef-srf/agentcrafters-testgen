"""Découpage dev/test de HumanEvalPack (Python), graine 42 : 40 dev, 60 test.

Les 64 tâches restantes ne sont pas utilisées. Le résultat est écrit dans
eval/split.json et versionné : le découpage ne change plus jamais.
Usage : uv run python -m eval.split

Campagne finale (étape 9) : « test30 » = 30 tâches tirées parmi les 60 de test (graine 42),
ajoutées au même fichier sans modifier dev ni test : uv run python -m eval.split --test30
"""

import json
import random

import typer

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


def sous_ensemble_final(test: list[str], graine: int = config.GRAINE_SPLIT) -> list[str]:
    ordre = lambda t: int(t.split("_")[1])  # noqa: E731
    return sorted(random.Random(graine).sample(test, config.TAILLE_TEST_FINAL), key=ordre)


def main(test30: bool = False) -> None:
    if test30:
        split = json.loads(config.FICHIER_SPLIT.read_text(encoding="utf-8"))
        nouveau = sous_ensemble_final(split["test"])
        if split.get("test30") not in (None, nouveau):
            raise SystemExit("test30 existe déjà avec une autre liste : on ne la change pas")
        split["test30"] = nouveau
        config.FICHIER_SPLIT.write_text(json.dumps(split, indent=2) + "\n", encoding="utf-8")
        print(f"test30 : {len(nouveau)} tâches -> {config.FICHIER_SPLIT}")
        return
    split = decouper()
    config.FICHIER_SPLIT.write_text(json.dumps(split, indent=2) + "\n", encoding="utf-8")
    print(f"{len(split['dev'])} dev, {len(split['test'])} test -> {config.FICHIER_SPLIT}")


if __name__ == "__main__":
    typer.run(main)
