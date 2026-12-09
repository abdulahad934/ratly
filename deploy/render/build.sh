#!/usr/bin/env bash
# Render build command (runs on every deploy). Render's free plan has no "pre-deploy" step, so the database
# migration runs here, as in Render's own Django guide.
set -o errexit -o nounset -o pipefail

echo "== Python packages"
pip install --upgrade pip
pip install -r requirements-server.txt

echo "== Settings check"
python manage.py check --deploy --fail-level ERROR

echo "== Static files (served by WhiteNoise)"
python manage.py collectstatic --no-input -v 0

echo "== Database"
python manage.py migrate --no-input

echo "== Demo catalogue and photos"
python manage.py load_preview
python manage.py ensure_admin_from_env
python manage.py check_stock
echo "== Build finished"
