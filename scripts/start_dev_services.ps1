# Starts PostgreSQL (with pgvector) and Redis inside WSL and keeps WSL alive.
# Usage: powershell -ExecutionPolicy Bypass -File scripts/start_dev_services.ps1
$ErrorActionPreference = "Stop"

Start-Process -FilePath "wsl" `
    -ArgumentList "-u", "root", "-e", "bash", "-c", "service postgresql start; service redis-server start; sleep infinity" `
    -WindowStyle Hidden

Start-Sleep -Seconds 2
wsl -u root -e bash -c "pg_isready -h 127.0.0.1 -p 5432 && redis-cli ping"
Write-Host "PostgreSQL and Redis are running in WSL."
