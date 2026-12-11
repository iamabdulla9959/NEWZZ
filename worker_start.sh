#!/usr/bin/env bash
set -e

# Ensure apps/api, apps/worker, packages, and root are discoverable on PYTHONPATH in both Docker and Native environments
export PYTHONPATH=".:/app:apps/api:/app/apps/api:apps/worker:/app/apps/worker:packages:/app/packages:${PYTHONPATH}"

echo "Starting NEWZZ Background Ingestion Worker on Render/Railway..."

if [[ "${DATABASE_URL}" == postgres* ]]; then
    echo "Waiting for database schema migrations to complete..."
    python -c "
import time, sys
from sqlalchemy import inspect
from app.db import engine
for _ in range(30):
    try:
        tables = set(inspect(engine).get_table_names())
        if {'ingestion_requests', 'sources', 'cards', 'editorial_history'}.issubset(tables):
            print('Schema ready.')
            sys.exit(0)
    except Exception as exc:
        print('Waiting for DB:', exc)
    time.sleep(2)
print('Proceeding after schema wait timeout.')
"
fi

# Execute canonical background ingestion scheduler
exec python apps/worker/worker/main.py
