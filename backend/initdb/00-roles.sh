#!/usr/bin/env bash
# Creates the five least-privilege roles (docs/BACKEND_SPEC.md section 4).
# Runs once, as the Postgres superuser, when the data volume is first initialised.
# Table-level grants, triggers and RLS policies are created by Alembic migrations (phase 1) as dealtrace_owner.
set -euo pipefail

for var in DEALTRACE_OWNER_PASSWORD DEALTRACE_APP_PASSWORD DEALTRACE_ASSISTANT_PASSWORD \
           DEALTRACE_SIM_PASSWORD DEALTRACE_EVAL_PASSWORD; do
  if [ -z "${!var:-}" ]; then
    echo "00-roles.sh: $var is empty. Run 'make secrets' first." >&2
    exit 1
  fi
done

# Passwords travel as psql variables and are quoted by psql (:'var'), never spliced into SQL text.
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
  -v owner_pw="$DEALTRACE_OWNER_PASSWORD" \
  -v app_pw="$DEALTRACE_APP_PASSWORD" \
  -v assistant_pw="$DEALTRACE_ASSISTANT_PASSWORD" \
  -v sim_pw="$DEALTRACE_SIM_PASSWORD" \
  -v eval_pw="$DEALTRACE_EVAL_PASSWORD" \
  -v db="$POSTGRES_DB" <<'SQL'
CREATE ROLE dealtrace_owner     LOGIN PASSWORD :'owner_pw';
CREATE ROLE dealtrace_app       LOGIN PASSWORD :'app_pw';
CREATE ROLE dealtrace_assistant LOGIN PASSWORD :'assistant_pw';
CREATE ROLE dealtrace_sim       LOGIN PASSWORD :'sim_pw';
CREATE ROLE dealtrace_eval      LOGIN PASSWORD :'eval_pw';

-- Only the owner creates objects. Nobody else may create in public.
ALTER DATABASE :"db" OWNER TO dealtrace_owner;
ALTER SCHEMA public OWNER TO dealtrace_owner;
REVOKE ALL ON DATABASE :"db" FROM PUBLIC;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT CONNECT ON DATABASE :"db" TO dealtrace_app, dealtrace_assistant, dealtrace_sim, dealtrace_eval;
GRANT USAGE ON SCHEMA public TO dealtrace_app, dealtrace_assistant, dealtrace_sim, dealtrace_eval;

-- Extensions need superuser for vector; phase 1's first migration repeats these with IF NOT EXISTS.
CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS btree_gist;
CREATE EXTENSION IF NOT EXISTS citext;
SQL

echo "00-roles.sh: created dealtrace_owner, dealtrace_app, dealtrace_assistant, dealtrace_sim, dealtrace_eval"
