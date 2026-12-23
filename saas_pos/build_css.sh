#!/usr/bin/env bash
# Rebuild static/css/app.css from static/src/app.css (Tailwind v4). Needs Node. The output is committed,
# so you only need this after changing templates or the design system.  ./build_css.sh --watch  while editing.
set -euo pipefail
cd "$(dirname "$0")"
[ -d node_modules/@tailwindcss/cli ] || npm install --silent --no-fund --no-audit
npx tailwindcss -i static/src/app.css -o static/css/app.css --minify "$@"
