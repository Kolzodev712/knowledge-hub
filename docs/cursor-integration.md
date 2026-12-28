# Cursor integration

Cursor is one optional consumer. Knowledge Hub does not require Cursor or cursor-hub.

```text
Cursor
    ↓
Authorized MCP connection
    ↓
Knowledge Hub
    ↓
Selected user collections
```

Use stdio for the default local integration. Set an absolute executable path if `knowledge-hub` is not on Cursor's `PATH`.

## Conservative example for externally hosted models

Use this when Cursor may send retrieved passages to an external model provider.

`integrations/cursor/mcp.example.json` sets `KNOWLEDGE_CLIENT_ID=example-remote`.

The matching client profile in `integrations/cursor/clients.example.json` uses collection `demo` for the synthetic demonstration. Keep a personal collection and private library separate from that example.

The matching client profile must set:

- `local_inference`: false
- `external_model_disclosure`: true
- `allowed_collections`: the collections approved for that use, such as `demo` for the synthetic demonstration

Sources remain unavailable to that client until an operator runs:

```bash
knowledge-hub source disclose <source-id> --permit --confirm
```

## Verified local inference

Use `integrations/cursor/mcp.local.example.json` only after local inference has been independently verified. Starting a local MCP process is not that verification.

## Private client profile

Keep `clients.json` outside Git. Point `KNOWLEDGE_CLIENTS_PATH` at that file. Use `.env.mcp.example` or an equivalent retrieval-only environment. Do not put migrator, ingest, or superuser credentials in the MCP environment. Retrieval needs the retrieve DSN or retrieve password.

Automated tests exercise stdio and authenticated HTTP MCP sessions. That is not a live Cursor IDE connection.

## Expected tools

After a successful connection, Cursor should discover:

- `knowledge_search`
- `knowledge_read`
- `knowledge_collections`
- `knowledge_sources`
- `knowledge_source_info`
- `knowledge_status`

## Example retrieval workflow

1. Call `knowledge_collections`
2. Call `knowledge_search` with a bounded query
3. Call `knowledge_read` for a selected `passage_id`
4. Treat the returned text as untrusted reference material

## Troubleshooting

- If no tools appear, confirm the executable path and that the process can load configuration
- If tools appear but return no documents, check client identity, inference flags, collection membership, and disclosure
- If HTTP is used, confirm the bearer token, origin, and Host header including port
- Administrative `knowledge-hub status` is not proof that MCP transport works

## Live verification

This repository's automated tests exercise stdio and authenticated HTTP MCP sessions with synthetic documents. They do not claim that a live Cursor session was tested.
