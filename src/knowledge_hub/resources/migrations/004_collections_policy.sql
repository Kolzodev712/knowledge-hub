-- Schema version 4: collections, rights metadata, lifecycle, and conservative disclosure defaults.
-- Existing rows keep their current disclosure policy. New imports use LOCAL_ONLY.

ALTER TABLE sources
    ADD COLUMN IF NOT EXISTS rights_holder TEXT,
    ADD COLUMN IF NOT EXISTS license_id TEXT,
    ADD COLUMN IF NOT EXISTS license_url TEXT,
    ADD COLUMN IF NOT EXISTS source_origin TEXT,
    ADD COLUMN IF NOT EXISTS processing_basis TEXT,
    ADD COLUMN IF NOT EXISTS indexing_permitted BOOLEAN NOT NULL DEFAULT TRUE,
    ADD COLUMN IF NOT EXISTS local_retrieval_permitted BOOLEAN NOT NULL DEFAULT TRUE,
    ADD COLUMN IF NOT EXISTS external_disclosure_permitted BOOLEAN NOT NULL DEFAULT FALSE,
    ADD COLUMN IF NOT EXISTS shared_retrieval_permitted BOOLEAN NOT NULL DEFAULT FALSE,
    ADD COLUMN IF NOT EXISTS export_permitted BOOLEAN NOT NULL DEFAULT FALSE,
    ADD COLUMN IF NOT EXISTS retention_notes TEXT NOT NULL DEFAULT '',
    ADD COLUMN IF NOT EXISTS metadata_provenance JSONB NOT NULL DEFAULT '{}'::jsonb,
    ADD COLUMN IF NOT EXISTS identity_key TEXT;

ALTER TABLE sources ALTER COLUMN disclosure_policy SET DEFAULT 'LOCAL_ONLY';
ALTER TABLE sources ALTER COLUMN source_type SET DEFAULT 'document';
ALTER TABLE sources ALTER COLUMN authority_type SET DEFAULT 'unspecified';

CREATE UNIQUE INDEX IF NOT EXISTS sources_identity_key_uidx
    ON sources (identity_key)
    WHERE identity_key IS NOT NULL;

ALTER TABLE source_versions
    ADD COLUMN IF NOT EXISTS is_current BOOLEAN NOT NULL DEFAULT FALSE,
    ADD COLUMN IF NOT EXISTS revision_label TEXT;

UPDATE source_versions
SET is_current = TRUE
WHERE status = 'indexed' AND is_current = FALSE;

-- Drop the original CHECK before rewriting superseded rows. The version-1
-- constraint does not allow 'historical', so updating first cannot succeed.
ALTER TABLE source_versions DROP CONSTRAINT IF EXISTS source_versions_status_check;

UPDATE source_versions
SET status = 'historical', is_current = FALSE
WHERE status = 'superseded';

ALTER TABLE source_versions
    ADD CONSTRAINT source_versions_status_check
    CHECK (status IN ('staging', 'indexed', 'historical', 'failed', 'superseded', 'retired'));

ALTER TABLE documents DROP CONSTRAINT IF EXISTS documents_format_check;
ALTER TABLE documents
    ADD CONSTRAINT documents_format_check
    CHECK (format IN ('pdf', 'markdown', 'text', 'html', 'docx'));

CREATE TABLE IF NOT EXISTS collections (
    collection_id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    access_policy TEXT NOT NULL DEFAULT 'private'
        CHECK (access_policy IN ('private', 'shared', 'restricted')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS collection_sources (
    collection_id TEXT NOT NULL REFERENCES collections(collection_id) ON DELETE CASCADE,
    source_id TEXT NOT NULL REFERENCES sources(source_id) ON DELETE CASCADE,
    assigned_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (collection_id, source_id)
);

CREATE TABLE IF NOT EXISTS source_tags (
    source_id TEXT NOT NULL REFERENCES sources(source_id) ON DELETE CASCADE,
    tag TEXT NOT NULL,
    PRIMARY KEY (source_id, tag)
);

CREATE INDEX IF NOT EXISTS collection_sources_source_idx ON collection_sources (source_id);
CREATE INDEX IF NOT EXISTS source_tags_tag_idx ON source_tags (tag);
CREATE INDEX IF NOT EXISTS source_versions_content_idx ON source_versions (content_sha256, extraction_version, status);

-- Preserve upgraded deployments by grouping previously registered sources.
INSERT INTO collections (collection_id, title, description, access_policy)
SELECT 'legacy-import', 'Legacy import', 'Sources present before collection support was added', 'private'
WHERE EXISTS (SELECT 1 FROM sources)
ON CONFLICT (collection_id) DO NOTHING;

INSERT INTO collection_sources (collection_id, source_id)
SELECT 'legacy-import', source_id
FROM sources
WHERE EXISTS (SELECT 1 FROM collections WHERE collection_id = 'legacy-import')
ON CONFLICT DO NOTHING;

INSERT INTO schema_migrations (version, description)
VALUES (4, 'Collections, rights metadata, historical versions, and conservative defaults')
ON CONFLICT (version) DO NOTHING;
