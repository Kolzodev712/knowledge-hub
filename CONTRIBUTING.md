# Contributing

Use synthetic documents and disposable PostgreSQL instances. Do not point tests or examples at a private library, a developer database, or production credentials.

Keep original documents, dumps, `.env`, and private catalogs outside Git.

Administrative mutation stays in the CLI. MCP remains read-only.

Install development and release tools with:

```bash
python -m pip install -e '.[dev,release]'
```

Run the local release verification command:

```bash
python scripts/verify_release.py
```

Use `python scripts/verify_release.py --export` for a source archive without Git history.

Required local tools include Python 3.11 or newer, development packages (`pytest`, `anyio`, `build`), Docker Engine, Docker Compose, pinned Gitleaks 8.30.1, `pip-audit`, and `pip-licenses`. Hosted CI is not used.

Directory secret scanning verifies a public source export without private development history. Git history scanning is a separate check for a development checkout.

See [docs/public-release.md](docs/public-release.md) before preparing a public source snapshot.

Do not include personal documents, private catalogs, extracted passages, credentials, or database dumps in issues or pull requests.
