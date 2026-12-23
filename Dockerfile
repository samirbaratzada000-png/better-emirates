FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DB_PATH=/data/better_emirates.db \
    UPLOAD_DIR=/data/uploads

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
RUN mkdir -p /data/uploads && useradd --create-home appuser && chown -R appuser /data
USER appuser

EXPOSE 8000
# One worker with threads: SQLite handles concurrent writes safely from a single process.
CMD ["sh", "-c", "gunicorn --workers 1 --threads 8 --timeout 180 -b 0.0.0.0:${PORT:-8000} --access-logfile - app:app"]
