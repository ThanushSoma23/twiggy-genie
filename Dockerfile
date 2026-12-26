# syntax=docker/dockerfile:1
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PORT=8080

WORKDIR /app

# Create a non-root user for least-privilege runtime execution.
RUN groupadd --system appgroup && useradd --system --gid appgroup --create-home appuser

# Install pinned, SHA-256-hashed runtime + agent dependencies (including MCP SDK & OpenAI 2.x)
# in their own layer for reproducible builds and clean caching.
COPY requirements.lock ./
RUN pip install --upgrade pip && \
    pip install --require-hashes --no-deps -r requirements.lock

# Copy package metadata and application source (no .env, tests, caches, or dataset files).
COPY pyproject.toml README.md ./
COPY app ./app
COPY scripts ./scripts

# Install the application package itself without modifying locked dependency versions.
RUN pip install --no-deps . && \
    chown -R appuser:appgroup /app

USER appuser

EXPOSE 8080

# Production startup:
# - Bind to 0.0.0.0 and Cloud Run's injected $PORT
# - Single worker while InMemoryConversationStore is process-local
# - No --reload; exec ensures SIGTERM reaches Uvicorn for graceful shutdown
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8080} --workers 1 --proxy-headers --forwarded-allow-ips='*'"]
