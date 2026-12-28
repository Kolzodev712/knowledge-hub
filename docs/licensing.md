# Software licensing

The project software and designated original assets are MIT-licensed.

That license does not grant rights to documents imported by users.

An automated inventory is not definitive legal clearance.

## Distribution contexts

- Publishing project source code: MIT plus retained third-party notices
- Distributing Python packages: include dependency license notices; `psycopg` packages report LGPL-3.0-only
- Distributing container images: the application license does not cover the PostgreSQL image or bundled native libraries
- Bundling third-party dependencies: preserve the notices required by those licenses
- Processing user-provided documents: the operator must have rights to index, retrieve, and disclose those documents

## Direct runtime dependencies

| Package | Declared version | Observed license metadata |
|---|---|---|
| mcp | 2.4.1 | MIT |
| psycopg | 3.3.11 | LGPL-3.0-only |
| psycopg-binary | 3.3.11 | LGPL-3.0-only |
| pypdf | 7.4.2 | BSD-3-Clause |
| fonttools | 4.69.1 | MIT |

`psycopg[binary,pool]` also installs `psycopg-pool`, whose metadata reports LGPL-3.0-only.

## Compatibility notes

- MIT, BSD, Apache-2.0, PSF-2.0, and MIT-0 generally require preservation of copyright and license notices when redistributed.
- `psycopg`, `psycopg-binary`, and `psycopg-pool` report LGPL-3.0-only. This is not legal advice. Confirm notice, relinking, and binary-distribution obligations before public release.
- `psycopg-binary` includes native libraries. Review the wheel and container image for additional notices.
- The PostgreSQL container image has its own license terms.

## Fixtures

Original fixtures and demonstration documents in `tests/fixtures/`, `demo/`, and generated test PDFs are original synthetic material.

## Unresolved questions

- Final legal review of LGPL client-library obligations for source, wheel, and container distribution
- Native-library notices inside `psycopg-binary` and the PostgreSQL image
- Whether any transitive package metadata is incomplete
