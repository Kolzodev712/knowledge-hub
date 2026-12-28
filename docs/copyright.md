# Copyright and source rights

Knowledge Hub distributes software, not third-party knowledge collections.

## User responsibility

Users are responsible for ensuring they have an appropriate legal basis to:

- Access their documents
- Process and index them
- Store derived representations
- Retrieve their contents
- Disclose content to external AI providers
- Share documents or excerpts with other users

Lawful possession does not automatically grant all of these rights. The software does not ensure copyright compliance. Legal exceptions, licenses, and restrictions vary by jurisdiction and source.

## No unauthorized acquisition

The service does not download copyrighted textbooks, bypass DRM, circumvent paywalls, or acquire documents from unauthorized repositories.

Encrypted documents are extracted only through legitimate supported access. Password-protected PDFs that cannot be opened with an empty password are rejected.

## Rights metadata

Optional source-rights fields include rights holder, license identifier or terms URL, source origin, operator-recorded processing basis, and permissions for indexing, local retrieval, external disclosure, shared retrieval, export, and retention.

`indexing_permitted`, `local_retrieval_permitted`, `external_disclosure_permitted`, and `disclosure_policy` are enforced. `shared_retrieval_permitted` and `export_permitted` are recorded for operator review and are not a separate MCP export path in this release.

Missing metadata does not mean unrestricted permission. Operator configuration records a decision. It is not independent legal verification.

## Conservative defaults

Newly imported private documents are indexed for local operator use. They are not approved for external-model disclosure by default.

The ingestion command records operator authorization to process the selected documents. Remote disclosure remains a separate decision.
