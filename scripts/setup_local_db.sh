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
# The test role is a separate account with CREATEDB so the app role itself
# never needs that privilege (the production role doesn't have it).
TEST_USER="${DB_USER}_test"

# The SQL is fed through stdin, so the password never appears in the process list.
sudo -u postgres psql -v ON_ERROR_STOP=1 \
  -v db_name="$DB_NAME" -v db_user="$DB_USER" -v test_user="$TEST_USER" <<SQL
-- App role: no CREATEDB — matches the production privilege level.
CREATE ROLE :"db_user" LOGIN PASSWORD '${DB_PASSWORD}';
CREATE DATABASE :"db_name" OWNER :"db_user" ENCODING 'UTF8';
-- Test role: CREATEDB only, same password for convenience. Used by Django's test runner.
CREATE ROLE :"test_user" LOGIN CREATEDB PASSWORD '${DB_PASSWORD}';
GRANT ALL PRIVILEGES ON DATABASE :"db_name" TO :"test_user";
SQL

echo "Created PostgreSQL user '$DB_USER' (no CREATEDB) and test user '$TEST_USER' (CREATEDB)."
echo "Add TEST = {'USER': '${TEST_USER}'} to DATABASES in settings if not already set."
