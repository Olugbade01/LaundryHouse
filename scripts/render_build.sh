#!/usr/bin/env bash
# Render runs this on every deploy. If any step fails, the deploy stops and the old version keeps running.
set -o errexit -o nounset -o pipefail

pip install --upgrade pip
pip install -r requirements.txt
python manage.py collectstatic --no-input
python manage.py migrate --no-input
python manage.py createcachetable
# Refuse to go live with unsafe settings (debug on, insecure cookies, etc.).
python manage.py check --deploy --fail-level WARNING
