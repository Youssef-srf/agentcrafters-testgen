"""Configuration commune : les tests marqués `docker` reconstruisent l'image si besoin."""

import pytest

from testgen import sandbox


@pytest.fixture(scope="session", autouse=True)
def image_sandbox_a_jour(request):
    if not any(item.get_closest_marker("docker") for item in request.session.items):
        return
    try:
        if not sandbox.image_a_jour():
            sandbox.construire_image()
    except Exception as exc:  # Docker absent ou arrêté
        pytest.skip(f"Docker indisponible : {exc}")
