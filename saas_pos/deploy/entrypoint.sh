#!/bin/sh
# Container start: migrate, create the demo restaurant on the very first start
# only (so deleting it from the Platform screen sticks), point table QR codes at
# SITE_URL, then serve. A seeding problem never stops the site from starting.
set -e
python manage.py migrate --noinput
if [ ! -f /data/.demo-seeded ]; then
  if python manage.py seed_demo; then touch /data/.demo-seeded; else echo "seed_demo failed; starting anyway"; fi
fi
python manage.py regenerate_qr || echo "regenerate_qr failed; starting anyway"
exec gunicorn config.wsgi -b 0.0.0.0:8000 --workers 2 --threads 4 \
  --timeout 60 --access-logfile - --forwarded-allow-ips='*'
