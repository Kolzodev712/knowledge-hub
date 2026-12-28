# Changelog

## [0.3.1] - 2026-12-28

### Removed

- GitHub Actions CI workflow

### Changed

- Package data is an explicit allowlist of runtime templates and SQL migrations
- External AI clients may retrieve only an explicitly approved current edition
- Search pagination reports a continuation offset after character-budget filtering
- MCP serve loads retrieval-only configuration and does not import administrative database secrets from the repository `.env`
- Index format `index-4` distinguishes repeated Markdown headings

### Fixed

- Repeated imports honor a newly introduced catalog denial before hashing or extraction
- Explicit JSON null and other non-boolean permission values are rejected
- Collection counts and status use the same `permitted_disclosure` visibility rules as search
- Unchanged-document reimport revalidates the current edition under the source lock
- Migration 007 demotes an unambiguous extra indexed edition left by a 0.3.0 rollback
- Git-ignored nested package files can no longer enter wheels, source distributions, or Docker build inputs
- Evaluation reports authorization checks instead of a constant zero unauthorized-failure count
- Git-ignored private configuration files can no longer enter wheels or source distributions
- First-import catalog denials and non-boolean permission values are rejected before hashing
- Catalog relative paths match exactly and do not match by suffix
- Restoring a previous edition, current-only search, retirement, and reactivation keep one current indexed version
- Default search limits clamp to a client's authorized ceiling
- Registration and catalog import no longer grant external disclosure

### Added

- Migration 007 for index-format identity and safe current-version recovery
- Post-build distribution validation, pinned secret scanning, a Compose end-to-end smoke test, and `scripts/verify_release.py` for local release verification
- Shared privacy validation for development checkouts, source exports, distributions, and Docker build inputs
- Explicit reviewed SQL migration packaging instead of a recursive migrations include
- Source-archive verification that does not require Git metadata
- Development extra `build` and a release extra for `pip-audit` and `pip-licenses`
- GitHub issue and pull request templates, plus private vulnerability reporting through GitHub security advisories

## [0.3.0] - 2026-12-26

### Changed

- Authorization is enforced through one client and disclosure contract
- External disclosure requires an explicit source flag and client authorization
- MCP responses return document text once and expose safe citations
- Ingestion commits registration, indexing, and collection assignment together
- Dry-run operations no longer modify collection membership
- Packaged wheels include SQL migrations and public configuration templates
- Extraction and index versions are independent of the application version
- Default Compose starts PostgreSQL only; HTTP is an optional overlay

### Fixed

- Schema version 3 databases with superseded versions can upgrade through migration 004
- Streamable HTTP accepts loopback Host headers that include the listen port
- PDF section continuations keep the page that actually contains the text
- Search budgets, Unicode fallback queries, and pagination order

### Added

- Synthetic retrieval evaluation command
- Stdio and authenticated HTTP MCP session tests
- Disclosure grant and revoke CLI workflow
- Fresh public-source snapshot procedure

## [0.2.0] - 2026-12-26

### Changed

- Product definition is domain-agnostic document indexing and controlled retrieval
- Arbitrary supported files can be ingested without a mandatory personal catalog
- Collections are first-class organization and access groups
- New imports default to local-only disclosure
- MCP access uses client profiles; unknown clients receive no collections
- Previous successful versions remain historically retrievable
- PDF segmentation uses section text rather than repeating full pages
- Streamable HTTP requires authentication
- External fetching is excluded from the supported release
- Tests use disposable databases and original fixtures

### Added

- Collection, retirement, reactivation, and purge commands
- HTML and DOCX extraction
- Client-profile configuration
- CI workflow, privacy validation hardening, and release-audit procedure

## [0.1.0] - 2026-12-26

### Added

- PostgreSQL schema, migrations, and scoped database roles
- PDF, Markdown, and text ingestion with page-aware provenance
- Lexical and identifier-aware retrieval
- Read-only MCP tools
- Administrative CLI
- Docker Compose deployment
