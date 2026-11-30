FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
COPY requirements-docker.txt .
RUN pip install --no-cache-dir -r requirements-docker.txt \
    && groupadd --system app && useradd --system --gid app --home-dir /app app \
    && mkdir -p /state /incoming && chown app:app /state
COPY --chown=app:app main.py app.py watch.py evaluate.py start_demo.py check_deliveries.py ./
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
