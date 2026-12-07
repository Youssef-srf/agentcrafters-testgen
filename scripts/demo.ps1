# Démo de soutenance (étape 10) : rejoue deux unités des campagnes finales, UNIQUEMENT depuis le cache.
#
#   powershell -NoProfile -ExecutionPolicy Bypass -File scripts\demo.ps1           # les deux parties
#   powershell -NoProfile -ExecutionPolicy Bypass -File scripts\demo.ps1 -Partie e # 1 : E sur HumanEval_29
#   powershell -NoProfile -ExecutionPolicy Bypass -File scripts\demo.ps1 -Partie c # 2 : C sur library_api
#
# Prérequis : Docker Desktop lancé ; .cache\llm_cache.sqlite des campagnes finales ; image du bac à sable
# construite (uv run testgen build-sandbox). Aucune clé API nécessaire : TESTGEN_CACHE_SEUL=1, une réponse
# absente du cache arrête la démo sans appeler l'API. Les tests sont réellement exécutés dans Docker.

param([ValidateSet("tout", "e", "c")][string]$Partie = "tout")

Set-Location (Split-Path $PSScriptRoot -Parent)
$env:PYTHONIOENCODING = "utf-8"
$env:TESTGEN_CACHE_SEUL = "1"                 # jamais d'appel à l'API (imposé aussi par eval.demo)
$env:TESTGEN_PROFIL = "gemma"                 # profil des campagnes finales : même empreinte de cache
Remove-Item Env:TESTGEN_FOURNISSEUR -ErrorAction SilentlyContinue
$env:HF_HUB_OFFLINE = "1"                     # HumanEvalPack lu dans le cache local de Hugging Face
$env:HF_DATASETS_OFFLINE = "1"

docker info *> $null
if ($LASTEXITCODE -ne 0) { Write-Host "Docker n'est pas lancé : démarrer Docker Desktop puis relancer." -ForegroundColor Red; exit 1 }
if (-not (Test-Path ".cache\llm_cache.sqlite")) { Write-Host "Cache des réponses absent (.cache\llm_cache.sqlite)." -ForegroundColor Red; exit 1 }

uv run python -m eval.demo --partie $Partie
exit $LASTEXITCODE
