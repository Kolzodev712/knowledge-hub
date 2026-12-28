# Limitations

## Supported

- Local ingestion of authorized PDF, Markdown, text, HTML, and DOCX documents
- PostgreSQL lexical and identifier-aware retrieval
- Collections and client-profile authorization
- Read-only MCP over stdio, with optional authenticated HTTP

## Unavailable in this release

- Semantic retrieval and embeddings
- OCR
- External web fetching
- Documentation-provider retrieval

## Unverified unless separately tested

- Live Cursor sessions
- Production multi-host HTTP deployments

## Residual constraints

- HTTP mode is local-first and token-gated
- Extraction can omit diagrams, images, and some mathematical notation
- Lexical search quality depends on language, extraction quality, and the configured text-search setting
- An authorized consumer can copy retrieved content
- Live deletion does not erase backups or WAL archives
- The software does not provide legal certification or copyright clearance
- Automated privacy checks cannot prove the absence of confidential text
