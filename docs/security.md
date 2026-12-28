# Security and privacy

## Storage

- Original documents: `KNOWLEDGE_LIBRARY_PATH`, outside the Git repository
- Derived passages and metadata: PostgreSQL volume
- Credentials: `.env` or an explicit `KNOWLEDGE_ENV_FILE`, not committed

## Access boundaries

- MCP consumers receive read-only retrieval tools
- Ingestion, retirement, purge, and disclosure changes require the CLI and the ingest role
- Retrieval uses a read-only database role
- A read-only database role does not by itself provide document-level confidentiality
- Application collection and disclosure policy is a separate control
- PostgreSQL is not published by the default Compose file
- Operators and processes with direct database credentials are outside the ordinary MCP authorization boundary

## Permission types

These permissions and lifecycle actions are distinct:

- Indexing permission (`indexing_permitted`) controls whether a document may be hashed, extracted, or stored
- Local retrieval permission (`local_retrieval_permitted`) controls whether an authorized local client may retrieve derived passages
- External disclosure permission (`external_disclosure_permitted`) controls whether an authorized external-model client may retrieve the current edition
- Retirement removes a source from ordinary retrieval without deleting derived rows
- Purge removes live derived representations and does not erase backups

New documents are private to external clients by default. Explicit approval grants access to the current edition only. Changed content or restoration of an older edition invalidates that approval. Historical editions remain available to authorized local clients and unavailable to external clients. Revocation takes immediate effect.

## Enforced permissions

These fields are enforced for ordinary MCP consumers:

- `indexing_permitted`
- `local_retrieval_permitted`
- `external_disclosure_permitted`
- `disclosure_policy`
- collection membership
- client `allowed_collections`
- client `local_inference` and `external_model_disclosure`
- client result and character limits, which cannot raise server limits
- client `permitted_disclosure` for search, source discovery, collection counts, passage counts, and status

## Informational or reserved fields

These fields are stored or configured but are not a separate MCP enforcement path in this release:

- `shared_retrieval_permitted`
- `export_permitted`
- client `allow_export`
- collection `access_policy`

`access_policy` records an operator label. Collection isolation for MCP is enforced through client `allowed_collections`.

## Client identity and disclosure

These properties are distinct:

- Client connection location
- Model inference location
- Client identity
- Document disclosure permission
- Collection access permission

Loopback connectivity, stdio transport, and a local MCP process do not grant local-inference or external-disclosure permission.

Newly imported documents default to `LOCAL_ONLY` and `external_disclosure_permitted=false`. Registration and catalog import do not grant external disclosure. Approval requires the explicit disclose command.

An explicit denial takes precedence over an approval label.

## Transport

stdio is the supported default within the local process boundary.

Streamable HTTP requires a bearer token, origin checks, host validation, and a safe bind address. Unauthenticated HTTP is rejected.

## Fetching

External fetching is excluded from the supported release.

## Logging

Routine logs do not include credentials or full private passages. Full query retention is off unless `KNOWLEDGE_LOG_QUERIES=true`.

## Residual risk

The service is not a sandbox. An operator with ingest credentials can read the private library. Deleting a live row does not erase database backups, snapshots, or WAL archives.
