-- Schema version 5: grants for collection tables and conservative default privileges.

GRANT SELECT, INSERT, UPDATE, DELETE ON
    collections, collection_sources, source_tags
TO kh_ingest;

GRANT SELECT ON
    collections, collection_sources, source_tags
TO kh_retrieve;

GRANT ALL ON ALL TABLES IN SCHEMA public TO kh_migrator;
GRANT ALL ON ALL SEQUENCES IN SCHEMA public TO kh_migrator;

ALTER DEFAULT PRIVILEGES FOR ROLE kh_migrator IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO kh_ingest;
ALTER DEFAULT PRIVILEGES FOR ROLE kh_migrator IN SCHEMA public
    GRANT SELECT ON TABLES TO kh_retrieve;

INSERT INTO schema_migrations (version, description)
VALUES (5, 'Grant collection-table privileges to ingestion and retrieval roles')
ON CONFLICT (version) DO NOTHING;
