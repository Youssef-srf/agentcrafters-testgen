# Campagne finale (étape 9) : 3 passes de A, B, C, D, E et E-chaîne sur les 30 tâches test30.
#
# À lancer dans un processus INDÉPENDANT de Claude Code, depuis un PowerShell ouvert par l'utilisateur :
#   Start-Process powershell -ArgumentList '-NoProfile','-ExecutionPolicy','Bypass','-File','scripts\campagne_finale.ps1' -WindowStyle Minimized
# Suivi :  Get-Content results\campagnes\test_final_gemma.log -Wait -Tail 20
# Arrêt :  fermer la fenêtre (ou Stop-Process) ; relancer la même commande reprend là où elle s'est arrêtée.
#
# Reprise sans perte (journal), quota du jour atteint -> attente de minuit (Pacifique) puis reprise.

Set-Location (Split-Path $PSScriptRoot -Parent)
$env:PYTHONIOENCODING = "utf-8"
$env:PYTHONUNBUFFERED = "1"
$env:COLUMNS = "160"
$env:TESTGEN_PROFIL = "gemma"                       # un seul profil : Gemma 4 31B pour tous les agents
Remove-Item Env:TESTGEN_FOURNISSEUR -ErrorAction SilentlyContinue   # jamais Ollama pour les résultats

$log = "results\campagnes\test_final_gemma.log"
New-Item -ItemType Directory -Force "results\campagnes" | Out-Null
"DÉBUT $(Get-Date -Format s)" | Out-File -Append -Encoding utf8 $log

# cmd /c : redirection en octets bruts (UTF-8), la redirection de PowerShell 5.1 écrirait de l'UTF-16.
cmd /c "uv run python -m eval.run_campaign --configs A,B,C,D,E,E-chaine --partie test30 --passes 3 --workers 8 --nom test_final_gemma --attendre-quota >> $log 2>&1"

"FIN $(Get-Date -Format s) code=$LASTEXITCODE" | Out-File -Append -Encoding utf8 $log
