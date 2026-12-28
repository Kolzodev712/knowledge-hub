-- Knowledge Hub schema version 1.
-- Authoritative searchable knowledge lives here. Original documents stay outside Git.

CREATE EXTENSION IF NOT EXISTS pg_trgm;

CREATE TABLE IF NOT EXISTS schema_migrations (
    version INTEGER PRIMARY KEY,
    applied_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    description TEXT NOT NULL
);

CREATE TABLE domains (
    domain_id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT ''
);

CREATE TABLE sources (
    source_id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    authors JSONB NOT NULL DEFAULT '[]'::jsonb,
    publisher TEXT,
    source_type TEXT NOT NULL,
    authority_type TEXT NOT NULL,
    disclosure_policy TEXT NOT NULL DEFAULT 'APPROVED_REMOTE_CONTEXT'
        CHECK (disclosure_policy IN ('LOCAL_ONLY', 'APPROVED_REMOTE_CONTEXT', 'RESTRICTED')),
    status TEXT NOT NULL DEFAULT 'registered'
        CHECK (status IN ('registered', 'indexed', 'retired', 'unavailable')),
    canonical_url TEXT,
    known_limitations TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE source_domains (
    source_id TEXT NOT NULL REFERENCES sources(source_id) ON DELETE CASCADE,
    domain_id TEXT NOT NULL REFERENCES domains(domain_id) ON DELETE RESTRICT,
    PRIMARY KEY (source_id, domain_id)
);

CREATE TABLE source_versions (
    source_version_id TEXT PRIMARY KEY,
    source_id TEXT NOT NULL REFERENCES sources(source_id) ON DELETE RESTRICT,
    edition_label TEXT,
    edition_year INTEGER,
    content_sha256 TEXT NOT NULL,
    extraction_version TEXT NOT NULL,
    status TEXT NOT NULL
        CHECK (status IN ('staging', 'indexed', 'failed', 'superseded', 'retired')),
    ingested_at TIMESTAMPTZ,
    original_filename TEXT,
    relative_path TEXT,
    page_count INTEGER,
    extraction_quality TEXT,
    notes TEXT NOT NULL DEFAULT '',
    UNIQUE (source_id, content_sha256, extraction_version)
);

CREATE TABLE documents (
    document_id TEXT PRIMARY KEY,
    source_version_id TEXT NOT NULL REFERENCES source_versions(source_version_id) ON DELETE CASCADE,
    format TEXT NOT NULL CHECK (format IN ('pdf', 'markdown', 'text')),
    original_locator TEXT NOT NULL
);

CREATE TABLE sections (
    section_id TEXT PRIMARY KEY,
    document_id TEXT NOT NULL REFERENCES documents(document_id) ON DELETE CASCADE,
    parent_section_id TEXT REFERENCES sections(section_id) ON DELETE CASCADE,
    path TEXT[] NOT NULL DEFAULT '{}',
    heading TEXT,
    ordinal INTEGER NOT NULL,
    page_start INTEGER,
    page_end INTEGER
);

CREATE TABLE passages (
    passage_id TEXT PRIMARY KEY,
    source_id TEXT NOT NULL REFERENCES sources(source_id) ON DELETE RESTRICT,
    source_version_id TEXT NOT NULL REFERENCES source_versions(source_version_id) ON DELETE CASCADE,
    document_id TEXT NOT NULL REFERENCES documents(document_id) ON DELETE CASCADE,
    section_id TEXT REFERENCES sections(section_id) ON DELETE SET NULL,
    ordinal INTEGER NOT NULL,
    section_path TEXT[] NOT NULL DEFAULT '{}',
    pdf_page_start INTEGER,
    pdf_page_end INTEGER,
    printed_page_label TEXT,
    content TEXT NOT NULL,
    content_sha256 TEXT NOT NULL,
    content_type TEXT NOT NULL,
    extraction_quality TEXT NOT NULL,
    provenance TEXT NOT NULL,
    identifiers TEXT NOT NULL DEFAULT '',
    search_vector TSVECTOR,
    UNIQUE (source_version_id, ordinal)
);

CREATE TABLE ingestion_runs (
    run_id TEXT PRIMARY KEY,
    started_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    finished_at TIMESTAMPTZ,
    status TEXT NOT NULL CHECK (status IN ('running', 'succeeded', 'failed', 'partial')),
    files_processed INTEGER NOT NULL DEFAULT 0,
    files_skipped INTEGER NOT NULL DEFAULT 0,
    extraction_failures INTEGER NOT NULL DEFAULT 0,
    validation_failures INTEGER NOT NULL DEFAULT 0,
    passage_count INTEGER NOT NULL DEFAULT 0,
    duration_ms INTEGER,
    summary JSONB NOT NULL DEFAULT '{}'::jsonb
);

CREATE TABLE web_snapshots (
    snapshot_id TEXT PRIMARY KEY,
    source_id TEXT REFERENCES sources(source_id) ON DELETE SET NULL,
    url TEXT NOT NULL,
    requested_version TEXT,
    resolved_version TEXT,
    version_match TEXT NOT NULL
        CHECK (version_match IN ('EXACT', 'COMPATIBLE_BUT_NOT_EXACT', 'VERSION_UNKNOWN', 'VERSION_MISMATCH', 'UNAVAILABLE')),
    content TEXT NOT NULL,
    content_sha256 TEXT NOT NULL,
    retrieved_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at TIMESTAMPTZ
);

CREATE INDEX source_domains_domain_idx ON source_domains (domain_id);
CREATE INDEX source_versions_source_idx ON source_versions (source_id, status);
CREATE INDEX passages_source_idx ON passages (source_id);
CREATE INDEX passages_version_idx ON passages (source_version_id, ordinal);
CREATE INDEX passages_search_idx ON passages USING GIN (search_vector);
CREATE INDEX passages_identifiers_trgm_idx ON passages USING GIN (identifiers gin_trgm_ops);
CREATE INDEX passages_content_trgm_idx ON passages USING GIN (content gin_trgm_ops);
CREATE INDEX web_snapshots_url_idx ON web_snapshots (url, requested_version);

INSERT INTO schema_migrations (version, description)
VALUES (1, 'Initial source, passage, ingestion, and documentation schema')
ON CONFLICT (version) DO NOTHING;
