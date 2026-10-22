# Container image for hosting the chatbot server (used by Hugging Face Spaces, works anywhere).
FROM python:3.12-slim

RUN pip install --no-cache-dir uv==0.13.5
# Hugging Face Spaces run containers as user 1000.
RUN useradd -m -u 1000 app
WORKDIR /app

COPY pyproject.toml uv.lock .python-version ./
RUN uv sync --frozen --no-install-project --no-dev
COPY src ./src
RUN uv sync --frozen --no-dev

ENV PATH="/app/.venv/bin:$PATH" \
    DATA_DIR=/app/data \
    FASTEMBED_CACHE_PATH=/app/models \
    TRUST_PROXY=true
# Download the embedding model at build time so the first question isn't slow.
RUN python -c "from site_chatbot.store import embed; embed(['warmup'])"

# Pre-crawled sites (optional): copied into the image so they survive restarts.
COPY data ./data
RUN chown -R app:app /app
USER app

EXPOSE 7860
CMD ["uvicorn", "site_chatbot.server:app", "--host", "0.0.0.0", "--port", "7860", "--proxy-headers", "--forwarded-allow-ips", "*"]
