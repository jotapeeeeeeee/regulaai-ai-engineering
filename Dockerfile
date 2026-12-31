FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/src

WORKDIR /app

RUN groupadd -r regula && useradd -r -g regula -d /app regula

COPY pyproject.toml README.md ./
COPY src ./src
COPY data ./data

RUN pip install --no-cache-dir . && mkdir -p /app/runtime && chown -R regula:regula /app

USER regula
ENV REGULAAI_DB_PATH=/app/runtime/regulaai.sqlite3

EXPOSE 8090
CMD ["python", "-m", "uvicorn", "regulaai.api.app:app", "--host", "0.0.0.0", "--port", "8090"]
