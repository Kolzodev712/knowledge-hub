-- Schema version 7: index-format identity, one indexed edition, and safe current-version recovery.

ALTER TABLE source_versions
    ADD COLUMN IF NOT EXISTS index_version TEXT NOT NULL DEFAULT 'index-3';

DO $$
DECLARE
    rec RECORD;
    current_count INTEGER;
    indexed_count INTEGER;
BEGIN
    FOR rec IN SELECT source_id, status FROM sources LOOP
        SELECT count(*) INTO current_count
        FROM source_versions
        WHERE source_id = rec.source_id AND is_current;
        SELECT count(*) INTO indexed_count
        FROM source_versions
        WHERE source_id = rec.source_id AND status = 'indexed';

        IF current_count > 1 THEN
            RAISE EXCEPTION
                'Cannot determine a unique current version for source %; restore a backup or recover the selected edition, then retry migration 007. Do not delete the database or rewrite applied migrations.',
                rec.source_id;
        END IF;

        IF current_count = 1 AND indexed_count > 1 THEN
            IF EXISTS (
                SELECT 1 FROM source_versions
                WHERE source_id = rec.source_id AND is_current AND status = 'indexed'
            ) THEN
                UPDATE source_versions
                SET status = 'historical', is_current = FALSE
                WHERE source_id = rec.source_id
                  AND status = 'indexed'
                  AND is_current IS NOT TRUE;
            ELSE
                RAISE EXCEPTION
                    'Cannot determine a unique current version for source %; restore a backup or recover the selected edition, then retry migration 007. Do not delete the database or rewrite applied migrations.',
                    rec.source_id;
            END IF;
        ELSIF indexed_count > 1 THEN
            RAISE EXCEPTION
                'Cannot determine a unique current version for source %; restore a backup or recover the selected edition, then retry migration 007. Do not delete the database or rewrite applied migrations.',
                rec.source_id;
        END IF;

        IF rec.status = 'indexed' AND current_count = 0 THEN
            IF indexed_count = 1 THEN
                UPDATE source_versions
                SET is_current = TRUE
                WHERE source_id = rec.source_id AND status = 'indexed';
            ELSE
                RAISE EXCEPTION
                    'Cannot determine a unique current version for source %; restore a backup or recover the selected edition, then retry migration 007. Do not delete the database or rewrite applied migrations.',
                    rec.source_id;
            END IF;
        END IF;

        IF rec.status = 'retired' AND current_count = 0 THEN
            -- Preserve retired rows. Reactivation will fail safely until an operator selects an edition.
            NULL;
        END IF;
    END LOOP;
END
$$;

CREATE UNIQUE INDEX IF NOT EXISTS source_versions_one_indexed_uidx
    ON source_versions (source_id)
    WHERE status = 'indexed';

DO $$
DECLARE
    constraint_name TEXT;
BEGIN
    SELECT con.conname INTO constraint_name
    FROM pg_constraint con
    JOIN pg_class rel ON rel.oid = con.conrelid
    WHERE rel.relname = 'source_versions'
      AND con.contype = 'u'
      AND pg_get_constraintdef(con.oid) LIKE '%content_sha256%'
      AND pg_get_constraintdef(con.oid) LIKE '%extraction_version%'
      AND pg_get_constraintdef(con.oid) NOT LIKE '%index_version%';
    IF constraint_name IS NOT NULL THEN
        EXECUTE format('ALTER TABLE source_versions DROP CONSTRAINT %I', constraint_name);
    END IF;
END
$$;

ALTER TABLE source_versions
    DROP CONSTRAINT IF EXISTS source_versions_content_format_uidx;
ALTER TABLE source_versions
    ADD CONSTRAINT source_versions_content_format_uidx
    UNIQUE (source_id, content_sha256, extraction_version, index_version);

-- Ambiguous legacy approvals must never become broader than an explicit true flag.
UPDATE sources
SET external_disclosure_permitted = FALSE
WHERE external_disclosure_permitted IS DISTINCT FROM TRUE;

INSERT INTO schema_migrations (version, description)
VALUES (7, 'Index-format identity, one indexed edition, and safe current-version recovery')
ON CONFLICT (version) DO NOTHING;
