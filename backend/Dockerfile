# SmartHotspot backend image: web (Gunicorn), worker and scheduler (Celery) (SDD 12.2).
FROM python:3.13-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    DJANGO_ENV=production

RUN useradd --create-home --uid 10001 smarthotspot
WORKDIR /app

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY --chown=smarthotspot:smarthotspot . .
# collectstatic needs settings that load; real secrets come from the environment at run time.
RUN DJANGO_SECRET_KEY=build-only SMARTHOTSPOT_ENCRYPTION_KEYS=build:MDEyMzQ1Njc4OWFiY2RlZjAxMjM0NTY3ODlhYmNkZWY= \
    RADIUS_SECRET_KEY=build-only DJANGO_ALLOWED_HOSTS=localhost TRUSTED_PROXY_NETWORKS=127.0.0.1/32 \
    python manage.py collectstatic --noinput

USER smarthotspot
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=4)"
CMD ["gunicorn", "config.wsgi:application", "--bind", "0.0.0.0:8000", "--workers", "5", \
     "--threads", "2", "--timeout", "30", "--max-requests", "2000", "--max-requests-jitter", "200", \
     "--access-logfile", "-"]
