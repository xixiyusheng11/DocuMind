#!/usr/bin/env bash
# Optional local development setup: PostgreSQL 16 + pgvector + Redis inside WSL.
# Run as root: wsl -u root -e bash scripts/setup_wsl_db.sh
set -euo pipefail

export DEBIAN_FRONTEND=noninteractive

apt-get update -qq
apt-get install -y -qq postgresql postgresql-contrib postgresql-16-pgvector redis-server

service postgresql start
service redis-server start

su - postgres -c "psql -v ON_ERROR_STOP=1 -c \"ALTER USER postgres PASSWORD 'documind';\""

if ! su - postgres -c "psql -tAc \"SELECT 1 FROM pg_roles WHERE rolname='documind'\"" | grep -q 1; then
    su - postgres -c "psql -v ON_ERROR_STOP=1 -c \"CREATE ROLE documind LOGIN PASSWORD 'documind' SUPERUSER;\""
fi

if ! su - postgres -c "psql -tAc \"SELECT 1 FROM pg_database WHERE datname='documind'\"" | grep -q 1; then
    su - postgres -c "createdb -O documind documind"
fi

su - postgres -c "psql -v ON_ERROR_STOP=1 -d documind -c 'CREATE EXTENSION IF NOT EXISTS vector;'"

pg_isready -h 127.0.0.1 -p 5432
redis-cli ping
echo "WSL PostgreSQL + pgvector + Redis are ready."
