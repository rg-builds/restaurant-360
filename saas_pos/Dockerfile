FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY . .
# Static files are collected at build time and served by WhiteNoise.
RUN python manage.py collectstatic --noinput \
 && useradd --create-home --uid 1000 app \
 && mkdir -p /data/media \
 && chown -R app:app /data /app

USER app
EXPOSE 8000
ENTRYPOINT ["sh", "deploy/entrypoint.sh"]
