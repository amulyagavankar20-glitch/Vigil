FROM python:3.11-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
EXPOSE 8000
# Migrate once, then serve. WEB_CONCURRENCY controls uvicorn workers. Approvals are serialized with a
# Postgres advisory lock, so >1 is safe when DATABASE_URL is Postgres (the Compose default).
ENV WEB_CONCURRENCY=1
CMD ["sh", "-c", "alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --workers ${WEB_CONCURRENCY}"]
