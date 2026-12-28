-- Schema version 2: scoped privileges for migration, ingestion, and retrieval roles.

GRANT USAGE ON SCHEMA public TO kh_migrator, kh_ingest, kh_retrieve;

GRANT ALL ON ALL TABLES IN SCHEMA public TO kh_migrator;
GRANT ALL ON ALL SEQUENCES IN SCHEMA public TO kh_migrator;

GRANT SELECT, INSERT, UPDATE, DELETE ON
    domains, sources, source_domains, source_versions, documents, sections,
    passages, ingestion_runs, web_snapshots
TO kh_ingest;
GRANT SELECT ON schema_migrations TO kh_ingest;

GRANT SELECT ON
    domains, sources, source_domains, source_versions, documents, sections,
    passages, web_snapshots, schema_migrations
TO kh_retrieve;

REVOKE ALL ON TABLE schema_migrations FROM kh_retrieve;
GRANT SELECT ON TABLE schema_migrations TO kh_retrieve;

ALTER DEFAULT PRIVILEGES FOR ROLE kh_migrator IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO kh_ingest;
ALTER DEFAULT PRIVILEGES FOR ROLE kh_migrator IN SCHEMA public
    GRANT SELECT ON TABLES TO kh_retrieve;

INSERT INTO schema_migrations (version, description)
VALUES (2, 'Grant scoped privileges to ingestion and retrieval roles')
ON CONFLICT (version) DO NOTHING;
