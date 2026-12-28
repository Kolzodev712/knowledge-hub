# Database

PostgreSQL is the primary store.

## Roles

- `kh_migrator` applies schema migrations
- `kh_ingest` registers collections and writes knowledge records
- `kh_retrieve` reads retrieval tables and cannot change schema or mutate knowledge rows

Default privileges do not grant the retrieval role write access to newly created tables.

## Main tables

- `collections`, `collection_sources`
- `domains`, `source_domains`, `source_tags`
- `sources`, `source_versions`, `documents`, `sections`, `passages`
- `ingestion_runs`
- `schema_migrations`

Passages belong to a source version. Collection membership is stored separately so the same passages can appear in more than one collection.

## Versions

A successful new edition becomes the current indexed version. Earlier successful versions remain `historical`. Failed ingestion does not rewrite the previous successful version. Exactly one current version is allowed per source.

## Migrations

Runtime SQL lives in the installed package resources. Apply with `knowledge-hub migrate`. Missing migration resources are an explicit failure.

- Versions 1–3: original schema, privileges, and administrative reads
- Version 4: collections, rights metadata, historical versions
- Version 5: collection grants
- Version 6: one current version per source and conservative disclosure defaults
- Version 7: index-format identity, one indexed edition, and safe current-version recovery

Migration 004 drops the version-1 status check before rewriting `superseded` rows to `historical`.

If more than one current version exists, migration 006 or 007 fails with recovery instructions and does not delete the database or rewrite applied migrations. When exactly one indexed current version exists, migration 007 demotes extra indexed non-current editions to historical and preserves their passages. Recover an ambiguous selection or restore a backup, then retry `knowledge-hub migrate`. Do not select a historical edition from timestamps alone.
