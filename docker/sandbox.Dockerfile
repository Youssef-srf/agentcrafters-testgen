# Image du bac à sable : le SEUL endroit où du code généré par un LLM est exécuté.
# Construction (depuis la racine du dépôt) :
#   docker build -f docker/sandbox.Dockerfile -t testgen-sandbox:latest docker
FROM python:3.11-slim

# Versions figées, identiques à l'environnement hôte (reproductibilité).
RUN pip install --no-cache-dir \
        pytest==9.2.0 \
        pytest-cov==7.1.0 \
        pytest-timeout==2.4.0 \
        coverage==7.18.0

# Utilisateur non root (uid 1000) : le code testé n'a aucun privilège.
RUN useradd --uid 1000 --create-home --shell /usr/sbin/nologin sandbox

COPY runner/run.py /opt/runner/run.py

# Pas de .pyc (système de fichiers en lecture seule), sortie non tamponnée,
# HOME dans /work (seul répertoire inscriptible, en tmpfs).
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HOME=/work

USER sandbox
WORKDIR /work
ENTRYPOINT ["python", "/opt/runner/run.py"]
