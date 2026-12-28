#!/bin/bash
set -euo pipefail

escape_sql_literal() {
  printf "%s" "$1" | sed "s/'/''/g"
}

escape_sql_ident() {
  printf '"%s"' "$(printf "%s" "$1" | sed 's/"/""/g')"
}

MIGRATOR_PASSWORD="$(escape_sql_literal "${KNOWLEDGE_MIGRATOR_PASSWORD}")"
INGEST_PASSWORD="$(escape_sql_literal "${KNOWLEDGE_INGEST_PASSWORD}")"
RETRIEVE_PASSWORD="$(escape_sql_literal "${KNOWLEDGE_RETRIEVE_PASSWORD}")"
DB_IDENT="$(escape_sql_ident "${POSTGRES_DB}")"

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<EOSQL
DO \$\$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'kh_migrator') THEN
    CREATE ROLE kh_migrator LOGIN PASSWORD '${MIGRATOR_PASSWORD}';
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'kh_ingest') THEN
    CREATE ROLE kh_ingest LOGIN PASSWORD '${INGEST_PASSWORD}';
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'kh_retrieve') THEN
    CREATE ROLE kh_retrieve LOGIN PASSWORD '${RETRIEVE_PASSWORD}';
  END IF;
END
\$\$;

GRANT CONNECT ON DATABASE ${DB_IDENT} TO kh_migrator, kh_ingest, kh_retrieve;
GRANT CREATE ON DATABASE ${DB_IDENT} TO kh_migrator;
GRANT USAGE, CREATE ON SCHEMA public TO kh_migrator;
GRANT USAGE ON SCHEMA public TO kh_ingest, kh_retrieve;
ALTER ROLE kh_retrieve SET default_transaction_read_only = on;
EOSQL
