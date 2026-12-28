# Ingestion

## Supported formats

- PDF
- Markdown
- Plain text
- Local HTML
- DOCX

Unsupported formats produce an explicit diagnostic. Scanned or empty PDFs fail extraction. OCR is not implemented.

Format and size are validated before expensive reads.

## Workflow

```bash
knowledge-hub collection create research
knowledge-hub ingest /path/to/private/documents --collection research --dry-run
knowledge-hub ingest /path/to/private/documents --collection research
```

A predefined catalog is optional. Catalog matches use exact normalized relative paths. Ambiguous matches are rejected.

## Dry-run

Dry-run reports planned extraction and collection assignment. It does not modify sources, metadata, memberships, versions, passages, documents, sections, ingestion history, disclosure permissions, or lifecycle state.

## Permissions

Known indexing denials, including catalog entries on first import and later catalog denials for an existing identity, stop ingestion before hashing, extraction, or persistence. A denial in either the catalog or the database takes precedence. Conflicting identities and ambiguous catalog matches are rejected. Permission fields accept only JSON booleans. Explicit null values are rejected. Omitted fields keep documented defaults.

The same eligibility rules apply to first import, repeated import, dry-run, force mode, and batch ingestion. Dry-run also validates collection existence and does not modify persistent state.

Partial metadata updates preserve omitted authors, publisher, source type, canonical URL, limitations, provenance, rights, tags, domains, permissions, and disclosure settings. Explicit user metadata takes precedence over embedded metadata and filename inference. Registration and ingestion never grant external disclosure. Changing disclosure requires:

```bash
knowledge-hub source disclose <source-id> --permit --confirm
knowledge-hub source disclose <source-id> --revoke --confirm
```

## Atomicity

Extraction runs outside the database transaction. The final transaction registers or updates the source, revalidates permissions and collection existence, writes the version, passages, search vectors, current-version transition, and collection assignment.

A failed operation preserves the previous successful state.

## Identity

- Repeated ingestion of unchanged content is idempotent
- Different documents with the same filename remain distinct
- Multiple collections can reference the same document
- Changed content at the same path becomes a new version
- Identical bytes do not merge documents that have distinct identities
- Reverting to previously indexed content restores that version as current
- A substituted document does not inherit external disclosure approval from the previous path

Explicit user metadata overrides embedded metadata. Embedded metadata overrides filename inference. Unknown metadata remains unknown.

## Directory import

Recursive import supports dry runs, collection selection, exclusions, bounded batch size, duplicate detection, and per-file failure reporting.

Escaped symlinks, paths outside the configured library, and files inside Git working trees are rejected.

## Resource bounds

Configurable limits cover file size, page count, extraction time, batch size, passage count, overlap, and passage length. Extraction runs in a separate process so a timeout can stop a hung parser.
