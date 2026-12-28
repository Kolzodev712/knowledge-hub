"""Doctor checks for configuration, database, retrieval, MCP, and security."""

from __future__ import annotations

from typing import Any

from knowledge_hub.access import AccessError, load_client_profiles, resolve_client
from knowledge_hub.config import REPO_ROOT, Settings
from knowledge_hub.db import DatabaseError, connection, fetch_one
from knowledge_hub.migrate import migration_files, migration_status
from knowledge_hub.privacy import library_inside_repo, redact_dsn
from knowledge_hub.resources import ResourceError, config_file

PASS = "PASS"
FAIL = "FAIL"
WARNING = "WARNING"
UNVERIFIED = "UNVERIFIED"
NOT_APPLICABLE = "NOT_APPLICABLE"

REQUIRED_TABLES = (
    "schema_migrations",
    "sources",
    "source_versions",
    "documents",
    "sections",
    "passages",
    "collections",
    "collection_sources",
)


def doctor(settings: Settings) -> dict[str, Any]:
    checks: list[dict[str, str]] = []

    def add(section: str, name: str, status: str, detail: str) -> None:
        checks.append({"section": section, "name": name, "status": status, "detail": detail})

    add("Configuration", "Configuration validity", PASS, "Settings loaded")
    try:
        files = migration_files()
        add("Configuration", "Runtime migrations", PASS, f"{len(files)} packaged migration(s)")
    except Exception:
        add("Configuration", "Runtime migrations", FAIL, "Packaged SQL migrations are missing")
    try:
        config_file("clients.example.json")
        config_file("sources.example.json")
        add("Configuration", "Runtime configuration templates", PASS, "Packaged templates are present")
    except ResourceError:
        add("Configuration", "Runtime configuration templates", FAIL, "Packaged configuration templates are missing")

    if settings.library_path is None:
        add("Configuration", "Private library availability", FAIL, "KNOWLEDGE_LIBRARY_PATH is unset")
    elif not settings.library_path.exists():
        add("Configuration", "Private library availability", FAIL, "Configured library path does not exist")
    elif library_inside_repo(settings.library_path, REPO_ROOT):
        add("Configuration", "Private library availability", FAIL, "Library path is inside the Git repository")
    else:
        add("Configuration", "Private library availability", PASS, "Library path exists outside the repository")

    try:
        profiles = load_client_profiles(settings)
        if settings.client_id:
            selected = resolve_client(settings)
            if selected.client_id == "unknown":
                add("Configuration", "Selected client profile", FAIL, "Configured client identity is unknown or reserved")
            else:
                add("Configuration", "Selected client profile", PASS, f"Client {selected.client_id} loaded")
        elif profiles:
            add("Configuration", "Client profiles", PASS, f"{len(profiles)} profile(s) loaded")
        else:
            add("Configuration", "Client profiles", WARNING, "No client profiles configured; MCP consumers receive no collections")
    except AccessError as exc:
        add("Configuration", "Client profiles", FAIL, str(exc))
    except Exception:
        add("Configuration", "Client profiles", FAIL, "Client profile configuration is invalid")

    try:
        with connection(settings.retrieve_dsn, settings) as conn:
            fetch_one(conn, "SELECT 1 AS ok")
            add("Database", "Connection status", PASS, "Retrieval role connected")
            try:
                mig = migration_status(settings)
                if mig["pending"]:
                    add("Database", "Migration status", FAIL, f"Pending migrations: {mig['pending']}")
                else:
                    add("Database", "Migration status", PASS, f"Schema version {mig['current']}")
            except DatabaseError:
                add("Database", "Migration status", WARNING, "Could not read migration state")
            missing = []
            for table in REQUIRED_TABLES:
                row = fetch_one(
                    conn,
                    """
                    SELECT 1 AS ok
                    FROM information_schema.tables
                    WHERE table_schema = 'public' AND table_name = %s
                    """,
                    (table,),
                )
                if not row:
                    missing.append(table)
            add(
                "Database",
                "Required schema objects",
                FAIL if missing else PASS,
                "Missing: " + ", ".join(missing) if missing else "Required tables present",
            )
            ext = fetch_one(conn, "SELECT extname FROM pg_extension WHERE extname = 'pg_trgm'")
            add(
                "Database",
                "Trigram extension availability",
                PASS if ext else FAIL,
                "pg_trgm present" if ext else "pg_trgm missing",
            )
            fts = fetch_one(conn, "SELECT cfgname FROM pg_ts_config WHERE cfgname = %s", (settings.fts_config,))
            add(
                "Database",
                "Full-text search configuration",
                PASS if fts else FAIL,
                f"text-search configuration {settings.fts_config}" if fts else "Configured text-search configuration is missing",
            )
            add("Database", "Optional vector extension status", NOT_APPLICABLE, "Semantic retrieval is not implemented")
            registered = fetch_one(conn, "SELECT count(*) AS n FROM sources")
            indexed = fetch_one(conn, "SELECT count(*) AS n FROM sources WHERE status = 'indexed'")
            versions = fetch_one(conn, "SELECT count(*) AS n FROM source_versions")
            passages = fetch_one(
                conn,
                """
                SELECT count(*) AS n
                FROM passages p
                JOIN source_versions v ON v.source_version_id = p.source_version_id
                WHERE v.status IN ('indexed', 'historical')
                """,
            )
            failed = fetch_one(conn, "SELECT count(*) AS n FROM ingestion_runs WHERE status IN ('failed','partial')")
            failed_n = int(failed["n"] if failed else 0)
            add("Knowledge", "Registered sources", PASS, str(registered["n"] if registered else 0))
            add("Knowledge", "Indexed sources", PASS, str(indexed["n"] if indexed else 0))
            add("Knowledge", "Source versions", PASS, str(versions["n"] if versions else 0))
            add("Knowledge", "Passage count", PASS, str(passages["n"] if passages else 0))
            add("Knowledge", "Failed ingestion runs", WARNING if failed_n else PASS, str(failed_n))
            add("Retrieval", "Full-text search query", UNVERIFIED, "Requires a live query against indexed fixtures")
            add("Retrieval", "Optional semantic search availability", NOT_APPLICABLE, "Deferred")
            add("Retrieval", "Source-policy enforcement", UNVERIFIED, "Policy functions exist; live enforcement is verified by tests")
            write_priv = fetch_one(
                conn,
                """
                SELECT has_table_privilege(current_user, 'sources', 'INSERT') AS can_insert,
                       has_table_privilege(current_user, 'passages', 'UPDATE') AS can_update,
                       has_table_privilege(current_user, 'collections', 'DELETE') AS can_delete
                """,
            )
            can_write = bool(write_priv and (write_priv["can_insert"] or write_priv["can_update"] or write_priv["can_delete"]))
            add(
                "Security",
                "Database role restrictions",
                FAIL if can_write else PASS,
                "Retrieval role cannot write" if not can_write else "Retrieval role has write privileges",
            )
    except DatabaseError:
        add("Database", "Connection status", FAIL, f"Could not connect with {redact_dsn(settings.retrieve_dsn)}")
    except Exception as exc:  # noqa: BLE001
        add("Database", "Connection status", FAIL, f"Database check failed: {exc.__class__.__name__}")

    add("MCP", "Server configuration", PASS, f"Transport default {settings.mcp_transport}")
    if settings.mcp_transport == "stdio":
        add("MCP", "Transport compatibility", UNVERIFIED, "stdio is the supported default; live client compatibility is unverified")
    elif not settings.mcp_token:
        add("MCP", "Transport compatibility", FAIL, "Streamable HTTP requires KNOWLEDGE_MCP_TOKEN")
    else:
        add("MCP", "Transport compatibility", UNVERIFIED, "Authenticated HTTP is configured; live transport checks are unverified")
    add("MCP", "Tool registration", UNVERIFIED, "Administrative status is not proof that MCP transport works")
    add("MCP", "Live Cursor integration", UNVERIFIED, "Requires a live Cursor session")
    bind = settings.mcp_host
    loopback = bind in {"127.0.0.1", "localhost", "::1"}
    add(
        "Security",
        "Endpoint exposure",
        PASS if settings.mcp_transport == "stdio" or loopback else WARNING,
        f"Configured host {bind}",
    )
    add(
        "Security",
        "External fetching",
        PASS if not settings.fetch_enabled else FAIL,
        "External fetching is excluded from the supported release",
    )
    add(
        "Security",
        "Private source configuration",
        PASS if settings.library_path and not library_inside_repo(settings.library_path, REPO_ROOT) else WARNING,
        "Private documents must remain outside Git",
    )
    return {"title": "KNOWLEDGE HUB HEALTH", "checks": checks}


def format_doctor(report: dict[str, Any]) -> str:
    lines = [report["title"], ""]
    current = None
    for check in report["checks"]:
        if check["section"] != current:
            current = check["section"]
            lines.append(current)
        lines.append(f"  {check['status']:<14} {check['name']}: {check['detail']}")
    return "\n".join(lines)
