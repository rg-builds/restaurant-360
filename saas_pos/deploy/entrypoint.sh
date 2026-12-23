#!/bin/sh
# Container start: migrate, seed the demo restaurant if it's missing, point the
# table QR codes at SITE_URL, then serve.
set -e
python manage.py migrate --noinput
python manage.py seed_demo            # skips when the demo restaurant exists
python manage.py regenerate_qr
exec gunicorn config.wsgi -b 0.0.0.0:8000 --workers 2 --threads 4 \
  --timeout 60 --access-logfile - --forwarded-allow-ips='*'
