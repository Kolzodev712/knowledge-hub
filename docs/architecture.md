# Architecture

Knowledge Hub has two entry points over one service implementation:

- Administrative CLI: collections, ingestion, lifecycle, migration, diagnostics
- Read-only MCP server: search, read, collection and source discovery, status

```text
User-provided documents
        ↓
Knowledge Hub
        ├── Ingestion
        ├── Extraction
        ├── Segmentation
        ├── Indexing
        ├── Storage
        ├── Search
        ├── Provenance
        └── Access control
                ↓
             MCP clients
                ↓
         Agent-specific reasoning
```

Original documents remain outside the repository. PostgreSQL stores metadata, extracted passages, collection memberships, and provenance.

The service does not call a language model. Ranking scores are retrieval scores, not confidence scores.

Collections organize documents and access. Tags and domains are optional subject labels. Documents are independently identifiable resources. Source versions are editions or revisions. Passages are searchable derived content.

Cursor is one optional consumer. cursor-hub is not a dependency.

Administrative mutation stays in the CLI. MCP remains read-only. New documents are private to external clients. External retrieval is limited to an explicitly approved current edition. Authorized local clients retain historical access.
