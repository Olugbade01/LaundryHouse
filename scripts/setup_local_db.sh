#!/usr/bin/env bash
# Creates the local PostgreSQL user and database for Adewumi LaundryHouse.
# Reads the names and password from .env, so the password never appears
# in your shell history. Run once, after installing PostgreSQL:
#   bash scripts/setup_local_db.sh
set -euo pipefail

cd "$(dirname "$0")/.."

# Read one KEY=value line from .env.
get_env() { grep -E "^$1=" .env | head -1 | cut -d= -f2-; }

DB_NAME="$(get_env DB_NAME)"
DB_USER="$(get_env DB_USER)"
DB_PASSWORD="$(get_env DB_PASSWORD)"

# CREATEDB lets Django create a throwaway database when running tests.
# The SQL is fed through stdin, so the password never appears in the process list.
sudo -u postgres psql -v ON_ERROR_STOP=1 \
  -v db_name="$DB_NAME" -v db_user="$DB_USER" <<SQL
CREATE ROLE :"db_user" LOGIN CREATEDB PASSWORD '${DB_PASSWORD}';
CREATE DATABASE :"db_name" OWNER :"db_user" ENCODING 'UTF8';
SQL

echo "Created PostgreSQL user '$DB_USER' and database '$DB_NAME'."
