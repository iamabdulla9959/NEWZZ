FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH="/app:/app/apps/api:/app/apps/worker:/app/packages:.:apps/api:apps/worker:packages"

WORKDIR /app

# Install runtime dependencies only (API never needs worker ML libs or test suites)
COPY apps/api/requirements.txt apps/api/requirements.txt
RUN grep -v '^pytest' apps/api/requirements.txt > /tmp/api-prod-requirements.txt && \
    pip install --no-cache-dir -r /tmp/api-prod-requirements.txt && \
    rm -f /tmp/api-prod-requirements.txt && \
    find /usr/local/lib/python3.11 -type d -name __pycache__ -exec rm -rf {} + 2>/dev/null || true

# Copy only runtime API files (skip tests, demo seeds, mobile, docs)
COPY apps/api/app apps/api/app
COPY apps/api/alembic apps/api/alembic
COPY apps/api/alembic.ini apps/api/alembic.ini
COPY apps/api/scripts/seed_sources.py apps/api/scripts/seed_sources.py
COPY apps/worker/worker/__init__.py apps/worker/worker/__init__.py
COPY apps/worker/worker/source_permissions.py apps/worker/worker/source_permissions.py
COPY packages/ packages/
COPY start.sh start.sh
RUN sed -i 's/\r$//' start.sh && chmod +x start.sh

ENV PORT=8000 \
    APP_ENV=production

EXPOSE 8000

CMD ["sh", "start.sh"]
