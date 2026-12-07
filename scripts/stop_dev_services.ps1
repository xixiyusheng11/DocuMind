# Stops all WSL processes, including PostgreSQL and Redis started by start_dev_services.ps1.
wsl --shutdown
Write-Host "WSL (and its PostgreSQL/Redis services) stopped."
