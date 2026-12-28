-- Schema version 6: one current version per source and conservative disclosure defaults.

DO $$
DECLARE
    conflict_id TEXT;
BEGIN
    SELECT source_id INTO conflict_id
    FROM source_versions
    WHERE is_current
    GROUP BY source_id
    HAVING count(*) > 1
    LIMIT 1;
    IF conflict_id IS NOT NULL THEN
        RAISE EXCEPTION
            'Cannot determine a unique current version for source %; restore a backup or recover the selected edition, then retry migration 006. Do not delete the database or rewrite applied migrations.',
            conflict_id;
    END IF;
END
$$;

CREATE UNIQUE INDEX IF NOT EXISTS source_versions_one_current_uidx
    ON source_versions (source_id)
    WHERE is_current;

UPDATE sources
SET external_disclosure_permitted = FALSE
WHERE external_disclosure_permitted IS DISTINCT FROM TRUE;

INSERT INTO schema_migrations (version, description)
VALUES (6, 'One current version per source and conservative external disclosure defaults')
ON CONFLICT (version) DO NOTHING;
