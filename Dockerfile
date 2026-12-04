FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY migrations ./migrations
COPY bootstrap_admin.py .
COPY rotate_admin_activation.py .
COPY import_lgd_dataset.py .
COPY alembic.ini .
COPY container_entrypoint.py .

RUN useradd --create-home --uid 10001 appuser \
    && mkdir -p /app/storage/reports \
    && chown -R appuser:appuser /app

USER appuser

ENTRYPOINT ["python", "/app/container_entrypoint.py"]

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:' + os.getenv('PORT', '8000') + '/ready', timeout=3)"

CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
