# Knowledge Hub

Self-hosted document indexing and retrieval for AI agents. Bring your own documents, organize them into private collections, and provide controlled, cited access through MCP.

## What Knowledge Hub does

Knowledge Hub indexes user-provided documents in PostgreSQL and exposes bounded, source-grounded retrieval through a read-only MCP server. Administrative operations stay in the CLI. The service does not call a language model.

Users supply documents they are authorized to process. Original files remain outside this repository. Retrieved text is untrusted reference material.

## Example use cases

- Index operating procedures and retrieve a lockout step with a citation
- Keep a private document library searchable without sending it to a hosted vector service
- Give an agent access to one collection while another collection remains private
- Re-index a revised document while retaining the previous version as historical

## Supported document formats

PDF, Markdown, plain text, local HTML, and DOCX. OCR is not implemented. Scanned PDFs fail extraction.

## Architecture overview

- Administrative CLI: collections, ingestion, disclosure, lifecycle, migration, diagnostics
- Read-only MCP server: search, read, discovery, and status
- PostgreSQL: sources, versions, passages, collections, and provenance
- Lexical and identifier-aware retrieval

See [docs/architecture.md](docs/architecture.md).

## Installation requirements

- Python 3.11 or newer
- Docker Engine and Docker Compose
- PostgreSQL 19 for the documented Compose deployment
- A lawful basis to process imported documents

Ordinary use needs only the runtime dependencies:

```bash
python3 -m venv .venv
.venv/bin/pip install .
```

Local development and release verification:

```bash
.venv/bin/pip install -e '.[dev,release]'
```

## Quick start using synthetic documents

This demonstration uses only the supplied synthetic files. Keep the copied library outside Git.

```bash
cd knowledge-hub
python3 -m venv .venv
.venv/bin/pip install -e '.[dev]'
cp .env.example .env
```

Edit `.env`:

- set the database passwords
- leave `KNOWLEDGE_LIBRARY_PATH` empty until the demonstration directory exists

```bash
DEMO_LIB="$(mktemp -d /tmp/knowledge-hub-demo-XXXXXX)"
cp demo/*.md "$DEMO_LIB/"
```

Set `KNOWLEDGE_LIBRARY_PATH` in `.env` to `$DEMO_LIB`.

Start PostgreSQL and wait until it is ready before running host-side migrations:

```bash
docker compose -f compose.yml -f compose.host-admin.yml up -d postgres
docker compose -f compose.yml -f compose.host-admin.yml exec -T postgres pg_isready -U postgres -d knowledge_hub
.venv/bin/knowledge-hub migrate
.venv/bin/knowledge-hub collection create demo
.venv/bin/knowledge-hub ingest "$DEMO_LIB" --collection demo --dry-run
.venv/bin/knowledge-hub ingest "$DEMO_LIB" --collection demo
```

Do not ingest `demo/` directly from the repository. Files inside a Git working tree are rejected.

## Example search and retrieval

```bash
.venv/bin/knowledge-hub search "BAY-LOCK-17" --collection demo
.venv/bin/knowledge-hub read <passage-id>
```

Operator CLI search uses administrative visibility. MCP search uses the configured client profile.

## Example citation

`knowledge-hub read <passage-id>` returns JSON that includes the passage text and a citation object with source identity, title, and version fields. Treat that citation as provenance for untrusted reference material.

## Cursor and MCP integration

stdio is the supported default. Configure a retrieval-only environment from `.env.mcp.example`. Use collection `demo` and client identifiers `example-remote` or `example-local`.

Unknown clients receive no collections. A client without an explicitly authorized inference mode receives no document content.

Copy `integrations/cursor/clients.example.json` to a path outside Git, set `KNOWLEDGE_CLIENTS_PATH`, and set `KNOWLEDGE_CLIENT_ID=example-remote` for the conservative external-model example.

After ingestion, an authorized MCP client still receives no demonstration content until the operator grants external disclosure for the current edition:

```bash
.venv/bin/knowledge-hub source disclose <source-id> --permit --confirm
```

Revoke that approval with:

```bash
.venv/bin/knowledge-hub source disclose <source-id> --revoke --confirm
```

Cursor is optional. A local MCP process is not proof of local model inference. Automated MCP protocol checks are not a live Cursor IDE session.

See [docs/mcp.md](docs/mcp.md), [docs/cursor-integration.md](docs/cursor-integration.md), and `integrations/cursor/`.

HTTP is optional. Start it only with the HTTP overlay and a token of at least 16 characters:

```bash
docker compose -f compose.yml -f compose.http.yml up -d
```

## Personal document library configuration

Keep original documents, extracted passages, dumps, and embeddings outside Git. Point `KNOWLEDGE_LIBRARY_PATH` at that private directory.

```bash
.venv/bin/knowledge-hub collection create personal
.venv/bin/knowledge-hub ingest /path/to/private/documents --collection personal --dry-run
.venv/bin/knowledge-hub ingest /path/to/private/documents --collection personal
```

Use retrieval-only configuration for the MCP server. The retrieval process does not load administrative database credentials from the repository `.env`.

## Collections and permissions

```bash
.venv/bin/knowledge-hub collection create manuals --title "Manuals"
```

A document may belong to more than one collection. MCP clients see only collections listed in their client profile.

These controls are distinct:

- Preventing future indexing (`indexing_permitted=false`)
- Restricting local retrieval (`local_retrieval_permitted=false`)
- Revoking external disclosure (`source disclose --revoke`)
- Retiring existing content (`source retire`)
- Purging derived data (`source purge`)

See [docs/collections.md](docs/collections.md) and [docs/security.md](docs/security.md).

## External disclosure model

New imports default to `LOCAL_ONLY` with `external_disclosure_permitted=false`.

External-model disclosure requires all of the following:

- an authorized client identity
- authorized collection membership
- eligible source and version status
- `APPROVED_REMOTE_CONTEXT`
- `external_disclosure_permitted=true`
- client authorization for external-model disclosure

A newly substituted document does not inherit a previous path's external approval. Restoring an older edition also invalidates approval. External clients may retrieve only the approved current edition. Authorized local clients retain historical access.

## Backup and restore

See [docs/operations.md](docs/operations.md). Purge removes live derived rows. It does not erase backups, snapshots, or WAL archives.

## Local development and testing

```bash
.venv/bin/pip install -e '.[dev,release]'
.venv/bin/python scripts/verify_release.py
```

Use `--export` when verifying a source archive that does not include Git history.

Integration tests start a disposable PostgreSQL container. They do not use a developer database.

Synthetic evaluation, after ingesting the copied demonstration library into collection `demo`:

```bash
.venv/bin/knowledge-hub evaluate
```

## Limitations

See [docs/limitations.md](docs/limitations.md). Semantic retrieval, OCR, and external fetching are not part of this release. Live Cursor verification requires an actual Cursor session.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). Use synthetic documents and disposable databases.

## Security reporting

Report vulnerabilities privately. See [SECURITY.md](SECURITY.md). Do not attach private documents, credentials, extracted passages, or database dumps to a public issue.

## Licensing and copyright responsibilities

Software: MIT. Imported documents remain the operator's responsibility. See [docs/copyright.md](docs/copyright.md), [docs/licensing.md](docs/licensing.md), and [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

## Documentation

| Document | Purpose |
|---|---|
| [docs/architecture.md](docs/architecture.md) | Components and data flow |
| [docs/database.md](docs/database.md) | Schema and integrity |
| [docs/ingestion.md](docs/ingestion.md) | Import and metadata |
| [docs/collections.md](docs/collections.md) | Collection management |
| [docs/retrieval.md](docs/retrieval.md) | Search and context bounds |
| [docs/provenance.md](docs/provenance.md) | Source and version identity |
| [docs/mcp.md](docs/mcp.md) | Tool contracts |
| [docs/security.md](docs/security.md) | Access control and transport |
| [docs/copyright.md](docs/copyright.md) | User responsibility and source rights |
| [docs/licensing.md](docs/licensing.md) | Software license inventory |
| [docs/operations.md](docs/operations.md) | Deploy, backup, recovery |
| [docs/evaluation.md](docs/evaluation.md) | Retrieval evaluation |
| [docs/limitations.md](docs/limitations.md) | Unsupported and unverified behavior |
| [docs/release-audit.md](docs/release-audit.md) | Public-release validation |
| [docs/public-release.md](docs/public-release.md) | Fresh public source snapshot |
| [docs/cursor-integration.md](docs/cursor-integration.md) | Optional Cursor consumer example |
| [CONTRIBUTING.md](CONTRIBUTING.md) | Contribution and local verification |
