FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

RUN useradd --create-home --uid 10001 --shell /usr/sbin/nologin knowledge

COPY pyproject.toml README.md LICENSE ./
COPY src ./src

RUN python - <<'PY'
from pathlib import Path

allowed = {
    "knowledge_hub/__init__.py",
    "knowledge_hub/__main__.py",
    "knowledge_hub/access.py",
    "knowledge_hub/cli.py",
    "knowledge_hub/collections.py",
    "knowledge_hub/config.py",
    "knowledge_hub/db.py",
    "knowledge_hub/diagnostics.py",
    "knowledge_hub/documentation.py",
    "knowledge_hub/evaluation.py",
    "knowledge_hub/extract_worker.py",
    "knowledge_hub/extraction.py",
    "knowledge_hub/identifiers.py",
    "knowledge_hub/ingestion.py",
    "knowledge_hub/lifecycle.py",
    "knowledge_hub/mcp_server.py",
    "knowledge_hub/migrate.py",
    "knowledge_hub/permissions.py",
    "knowledge_hub/privacy.py",
    "knowledge_hub/py.typed",
    "knowledge_hub/retrieval.py",
    "knowledge_hub/segmentation.py",
    "knowledge_hub/sources.py",
    "knowledge_hub/status.py",
    "knowledge_hub/versions.py",
    "knowledge_hub/resources/README.md",
    "knowledge_hub/resources/__init__.py",
    "knowledge_hub/resources/config/authoritative-sources.json",
    "knowledge_hub/resources/config/clients.example.json",
    "knowledge_hub/resources/config/domains.json",
    "knowledge_hub/resources/config/retrieval-policy.example.json",
    "knowledge_hub/resources/config/sources.example.json",
    "knowledge_hub/resources/migrations/001_schema.sql",
    "knowledge_hub/resources/migrations/002_privileges.sql",
    "knowledge_hub/resources/migrations/003_admin_reads.sql",
    "knowledge_hub/resources/migrations/004_collections_policy.sql",
    "knowledge_hub/resources/migrations/005_privileges.sql",
    "knowledge_hub/resources/migrations/006_release_hardening.sql",
    "knowledge_hub/resources/migrations/007_version_lifecycle.sql",
}
root = Path("src")
present = {
    path.relative_to(root).as_posix()
    for path in root.rglob("*")
    if path.is_file()
    and "__pycache__" not in path.parts
    and path.suffix != ".pyc"
    and not any(part.endswith(".egg-info") for part in path.parts)
}
missing = sorted(allowed - present)
unexpected = sorted(present - allowed)
if missing or unexpected:
    raise SystemExit(f"package allowlist mismatch missing={missing} unexpected={unexpected}")
PY

RUN pip install --no-cache-dir --upgrade 'pip>=26.2' \
    && pip install --no-cache-dir .

USER knowledge

EXPOSE 8765

CMD ["knowledge-hub", "serve", "--transport", "stdio"]
