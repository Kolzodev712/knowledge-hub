-- Schema version 3: allow the retrieval role to read ingestion-run summaries
-- for doctor/status. MCP consumers still receive only bounded status fields.

GRANT SELECT ON ingestion_runs TO kh_retrieve;

INSERT INTO schema_migrations (version, description)
VALUES (3, 'Allow retrieval role to read ingestion run summaries')
ON CONFLICT (version) DO NOTHING;
