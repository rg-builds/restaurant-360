#!/bin/sh
# Run on the server: pull the latest main from GitHub, rebuild and restart.
# The settings file (saas_pos/.env) and the data volume are left alone.
set -e
cd "$(dirname "$0")/../.."
git pull --ff-only
cd saas_pos
docker compose up -d --build
sleep 30
docker compose ps
