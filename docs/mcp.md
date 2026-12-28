# MCP

The supported default transport is stdio.

## Tools

| Tool | Responsibility |
|---|---|
| `knowledge_search` | Search authorized indexed content |
| `knowledge_read` | Retrieve an authorized passage |
| `knowledge_collections` | Discover accessible collections |
| `knowledge_sources` | Discover accessible documents and sources |
| `knowledge_source_info` | Inspect authorized provenance |
| `knowledge_status` | Inspect consumer-safe service status |

Administrative mutation tools are not exposed.

Every tool uses the same client, collection, status, version, and disclosure contract. External-model clients see only an explicitly approved current edition.

Discovery tools accept bounded `limit` and `offset` values and return pagination metadata.

Configure the MCP process with retrieval-only settings. See `.env.mcp.example`. The retrieval process does not load administrative database credentials from the repository `.env`.

## Response contract

Search returns document text once, in `excerpt`. Read returns the primary passage once, in `content`. Context entries for the primary passage identify the passage and do not repeat its text.

Responses include:

- `untrusted: true`
- `instruction_authority: none`
- structured `citation` fields
- a safe `provenance` string built from the citation allowlist

Consumer responses do not include library paths, original filenames, content hashes, or administrative locators.

Unauthorized and missing identifiers both return `Resource not found`.

This contract changed in 0.3.0. Clients that expected a duplicated `reference` object must use `excerpt` or `content`.

## Client profiles

Set `KNOWLEDGE_CLIENT_ID` and `KNOWLEDGE_CLIENTS_PATH`.

- Unknown or reserved client identifiers receive no collections
- Boolean fields must be JSON booleans
- Wildcard collection access is not supported
- A client without `local_inference` or `external_model_disclosure` receives no document content
- Loopback, stdio, and local process location do not imply local model inference

## Streamable HTTP

HTTP mode requires `KNOWLEDGE_MCP_TOKEN`. Unauthenticated requests are rejected. Origins outside `KNOWLEDGE_MCP_ALLOWED_ORIGINS` are rejected. Host headers are validated, including loopback authorities that contain the listen port.

The default bind address is loopback. The optional Compose overlay publishes `127.0.0.1:8765`.

## Optional documentation provider

External documentation fetching is excluded from the supported release.
