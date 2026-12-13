#!/usr/bin/env bash
set -e

# Ensure apps/api, apps/worker, packages, and root are discoverable on PYTHONPATH in both Docker and Native environments
export PYTHONPATH=".:/app:apps/api:/app/apps/api:apps/worker:/app/apps/worker:packages:/app/packages:${PYTHONPATH}"

echo "Starting NEWZZ Backend on Render..."

# Apply database migrations if alembic is configured and postgresql is target
if [ -f "apps/api/alembic.ini" ] && [[ "${DATABASE_URL}" == postgres* ]]; then
    echo "Applying Alembic database migrations on PostgreSQL..."
    MIGRATE_OK=0
    for attempt in $(seq 1 12); do
        if alembic -c apps/api/alembic.ini upgrade head; then
            MIGRATE_OK=1
            break
        fi
        echo "PostgreSQL not ready for migrations (attempt ${attempt}/12); retrying in 5s..."
        sleep 5
    done
    if [ "${MIGRATE_OK}" -ne 1 ]; then
        echo "ERROR: Alembic migration failed after 12 attempts."
        exit 1
    fi
    if [ -f "apps/api/scripts/seed_sources.py" ]; then
        echo "Ensuring canonical news sources are seeded..."
        python apps/api/scripts/seed_sources.py || true
    fi
fi

# Launch FastAPI web application with Uvicorn (Web API service only)
echo "Launching FastAPI server on port ${PORT:-8000}..."
exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}" --app-dir apps/api
