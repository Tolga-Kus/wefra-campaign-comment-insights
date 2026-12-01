FROM postgres:16-trixie AS postgres_tools
FROM python:3.12-slim-trixie
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
COPY requirements-docker.txt .
RUN apt-get update && apt-get install -y --no-install-recommends libpq5 liblz4-1 libzstd1 \
    && rm -rf /var/lib/apt/lists/* \
    && pip install --no-cache-dir -r requirements-docker.txt \
    && groupadd --system app && useradd --system --gid app --home-dir /app app \
    && mkdir -p /state /incoming /backups && chown app:app /state /backups
COPY --from=postgres_tools /usr/lib/postgresql/16/bin/pg_dump /usr/lib/postgresql/16/bin/pg_restore /usr/local/bin/
RUN pg_dump --version && pg_restore --version
COPY --chown=app:app main.py app.py watch.py evaluate.py start_demo.py check_deliveries.py backup.py verify_submission.py ./
COPY --chown=app:app campaign_insights campaign_insights
COPY --chown=app:app scripts scripts
COPY --chown=app:app tests tests
COPY --chown=app:app examples examples
COPY --chown=app:app prompts prompts
COPY --chown=app:app web web
COPY --chown=app:app compose.yaml Dockerfile ./
COPY --chown=app:app .github/workflows/checks.yml .github/workflows/checks.yml
USER app
EXPOSE 8000
CMD ["python", "app.py", "--output", "/state", "--host", "0.0.0.0"]
