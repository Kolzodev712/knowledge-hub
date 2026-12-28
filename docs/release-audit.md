# Public-release validation

Automated checks:

```bash
.venv/bin/python scripts/verify_release.py
```

Use `--export` when verifying a public source snapshot that does not include private development history. Export verification inspects the filesystem, including ignored files that exist in the snapshot, and does not require Git metadata. Directory scanning and Git history scanning are distinct checks.

Filename, ignore-rule, and secret-scanner checks cannot prove that a repository contains no confidential or copyrighted text.

## Manual release audit

1. Inspect the tracked tree, the intended source export, built wheels, source distributions, Docker build context, and the built image
2. Confirm packaged configuration templates contain no personal publications or private taxonomy
3. Confirm demonstration documents are original
4. Confirm `.env` and private catalogs are absent
5. Confirm tests and examples use synthetic fixtures only
6. Review Git author and committer email privacy before publication
7. If sensitive historical material exists on a hosting provider outside the current branch, do not treat a clean checkout as proof of removal. Do not rewrite history unless the owner explicitly authorizes that separate action.

See [public-release.md](public-release.md) for the fresh snapshot procedure.

Publish only after local release verification has passed.
