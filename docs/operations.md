# Operations

## Start

```bash
cp .env.example .env
# edit secrets and KNOWLEDGE_LIBRARY_PATH
docker compose -f compose.yml -f compose.host-admin.yml up -d postgres
docker compose -f compose.yml -f compose.host-admin.yml exec -T postgres pg_isready -U postgres -d knowledge_hub
knowledge-hub migrate
```

PostgreSQL data lives in the `kh-pgdata` volume. The default Compose file does not publish the database port and does not start an HTTP retrieval service.

For host-side administration:

```bash
docker compose -f compose.yml -f compose.host-admin.yml up -d postgres
```

Optional authenticated HTTP:

```bash
docker compose -f compose.yml -f compose.http.yml up -d
```

HTTP requires `KNOWLEDGE_MCP_TOKEN`. The published port is `127.0.0.1:8765`.

## Host CLI

```bash
knowledge-hub migrate
knowledge-hub collection create personal
knowledge-hub ingest /path/to/private/documents --collection personal
knowledge-hub serve --transport stdio
```

The ingest Compose profile also requires `KNOWLEDGE_INGEST_COLLECTION` and a library path.

## Backup

```bash
docker compose exec postgres pg_dump -U postgres knowledge_hub > /secure/path/knowledge_hub.dump
```

Store dumps outside this repository.

## Restore

Restore into a fresh volume with `psql` or `pg_restore`, then run `knowledge-hub migrate`.

## Upgrade

1. Back up the database
2. Install the new application
3. Apply migrations
4. Restart retrieval

Schema versions 1 through 7 upgrade in place. Migration 004 drops the original version-status check before rewriting superseded rows to historical. Duplicate current selections fail safely with recovery instructions. When a 0.3.0 rollback left one indexed current edition and another indexed non-current edition, migration 007 keeps the current edition and demotes the extra indexed row. Existing databases do not need to be deleted.

Existing sources are attached to the `legacy-import` collection. External disclosure remains unavailable unless `external_disclosure_permitted` is explicitly true.

A documentation-only application release does not change `extract-3` or `index-4` and does not create duplicate editions. Identical bytes do not reuse an obsolete extraction or indexing format.

## Lifecycle

```bash
knowledge-hub source retire <source-id> --confirm
knowledge-hub source reactivate <source-id> --confirm
knowledge-hub source purge <source-id> --confirm
knowledge-hub source disclose <source-id> --permit --confirm
knowledge-hub source disclose <source-id> --revoke --confirm
```

These lifecycle actions are distinct:

- `indexing_permitted=false` prevents future indexing
- `local_retrieval_permitted=false` restricts local retrieval
- `source disclose --revoke` revokes external disclosure
- `source retire` retires existing content from ordinary retrieval
- `source purge` removes live derived representations

Retirement disables ordinary retrieval. Ordinary ingestion does not reactivate a retired document. Reactivation restores one previously ingested version with stored passages.

Purge removes live derived representations. It does not delete the original source file. It does not erase backups, snapshots, or WAL archives.

## Recovery

If ingestion fails, the previous successful version remains current. Re-run the failed file after correcting the cause.
