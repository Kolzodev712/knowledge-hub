"""Environment and packaged configuration loading."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import quote

from knowledge_hub.resources import ResourceError, config_file, read_text


def _detect_checkout() -> Path | None:
    here = Path(__file__).resolve()
    candidate = here.parents[2]
    if (candidate / "pyproject.toml").is_file() and (candidate / "src" / "knowledge_hub").is_dir():
        return candidate
    container = Path("/app")
    if (container / "pyproject.toml").is_file():
        return container
    return None


CHECKOUT_ROOT = _detect_checkout()
REPO_ROOT = CHECKOUT_ROOT or Path(__file__).resolve().parents[2]

FTS_CONFIGS = {
    "simple",
    "english",
    "spanish",
    "french",
    "german",
    "italian",
    "portuguese",
    "dutch",
    "russian",
    "swedish",
    "norwegian",
    "danish",
    "finnish",
    "hungarian",
    "romanian",
    "turkish",
}


RETRIEVAL_ENV_KEYS = {
    "KNOWLEDGE_RETRIEVE_DSN",
    "KNOWLEDGE_RETRIEVE_PASSWORD",
    "KNOWLEDGE_RETRIEVE_DSN_USER",
    "KNOWLEDGE_DB_HOST",
    "KNOWLEDGE_DB_PORT",
    "KNOWLEDGE_DB_NAME",
    "KNOWLEDGE_DB_TIMEOUT_SECONDS",
    "KNOWLEDGE_DB_STATEMENT_TIMEOUT_MS",
    "KNOWLEDGE_CLIENT_ID",
    "KNOWLEDGE_CLIENTS_PATH",
    "KNOWLEDGE_CONSUMER_CLASS",
    "KNOWLEDGE_SEARCH_LIMIT_DEFAULT",
    "KNOWLEDGE_SEARCH_LIMIT_MAX",
    "KNOWLEDGE_EXCERPT_CHARS",
    "KNOWLEDGE_READ_CONTEXT_MAX",
    "KNOWLEDGE_READ_CHARS_MAX",
    "KNOWLEDGE_SOURCE_DIVERSITY",
    "KNOWLEDGE_QUERY_MAX_CHARS",
    "KNOWLEDGE_FILTER_MAX_COUNT",
    "KNOWLEDGE_FTS_CONFIG",
    "KNOWLEDGE_MCP_TRANSPORT",
    "KNOWLEDGE_MCP_HOST",
    "KNOWLEDGE_MCP_PORT",
    "KNOWLEDGE_MCP_TOKEN",
    "KNOWLEDGE_MCP_ALLOWED_ORIGINS",
    "KNOWLEDGE_MCP_ALLOW_NON_LOOPBACK",
    "KNOWLEDGE_LOG_LEVEL",
    "KNOWLEDGE_LOG_QUERIES",
    "KNOWLEDGE_DOMAINS_PATH",
}


def _load_dotenv(path: Path, *, allowed_keys: set[str] | None = None) -> None:
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip("'").strip('"')
        if allowed_keys is not None and key not in allowed_keys:
            continue
        os.environ.setdefault(key, value)


def load_env(*, retrieval_only: bool = False) -> None:
    allowed = RETRIEVAL_ENV_KEYS if retrieval_only else None
    explicit = os.environ.get("KNOWLEDGE_ENV_FILE", "").strip()
    if explicit:
        _load_dotenv(Path(explicit).expanduser(), allowed_keys=allowed)
        return
    if os.environ.get("KNOWLEDGE_SKIP_DOTENV", "").strip().lower() in {"1", "true", "yes", "on"}:
        return
    if CHECKOUT_ROOT is not None:
        _load_dotenv(CHECKOUT_ROOT / ".env", allowed_keys=allowed)


def _int(name: str, default: int, *, minimum: int | None = None, maximum: int | None = None) -> int:
    raw = os.environ.get(name)
    if raw is None or raw == "":
        value = default
    else:
        try:
            value = int(raw)
        except ValueError as exc:
            raise ConfigError(f"{name} must be an integer") from exc
    if minimum is not None and value < minimum:
        raise ConfigError(f"{name} must be >= {minimum}")
    if maximum is not None and value > maximum:
        raise ConfigError(f"{name} must be <= {maximum}")
    return value


def _bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None or raw == "":
        return default
    lowered = raw.strip().lower()
    if lowered in {"1", "true", "yes", "on"}:
        return True
    if lowered in {"0", "false", "no", "off"}:
        return False
    raise ConfigError(f"{name} must be a boolean")


def _csv(name: str) -> tuple[str, ...]:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return ()
    return tuple(part.strip() for part in raw.split(",") if part.strip())


def packaged_config_path(name: str) -> Path:
    resource = config_file(name)
    return Path(str(resource))


def _optional_path(name: str, default: Path | None = None) -> Path | None:
    raw = os.environ.get(name, "").strip()
    if raw:
        return Path(raw).expanduser()
    return default


@dataclass(frozen=True)
class Settings:
    retrieve_dsn: str
    ingest_dsn: str
    migrator_dsn: str
    db_timeout_seconds: int
    statement_timeout_ms: int
    library_path: Path | None
    search_limit_default: int
    search_limit_max: int
    excerpt_chars: int
    read_context_max: int
    read_chars_max: int
    source_diversity: int
    query_max_chars: int
    filter_max_count: int
    consumer_class: str
    client_id: str
    mcp_transport: str
    mcp_host: str
    mcp_port: int
    mcp_token: str
    mcp_allowed_origins: tuple[str, ...]
    mcp_allow_non_loopback: bool
    fetch_enabled: bool
    fetch_timeout_seconds: int
    fetch_max_bytes: int
    cache_ttl_seconds: int
    log_level: str
    log_queries: bool
    domains_path: Path
    catalog_path: Path | None
    clients_path: Path
    retrieval_policy_path: Path
    documentation_provider_enabled: bool
    fts_config: str
    passage_max_chars: int
    passage_overlap: int
    max_file_bytes: int
    max_pages: int
    max_passages: int
    max_batch_files: int
    extract_timeout_seconds: int
    ingest_exclude_dirs: tuple[str, ...]
    ingest_exclude_files: tuple[str, ...]
    require_library: bool

    def require_library_path(self) -> Path:
        if self.library_path is None:
            raise ConfigError("KNOWLEDGE_LIBRARY_PATH is not set")
        if not self.library_path.exists():
            raise ConfigError("Configured library path does not exist")
        return self.library_path


class ConfigError(ValueError):
    """Raised when configuration is missing or invalid."""


def build_dsn(user: str, password: str, host: str, port: str, name: str) -> str:
    return (
        f"postgresql://{quote(user, safe='')}:{quote(password, safe='')}"
        f"@{host}:{port}/{quote(name, safe='')}"
    )


def _dsn(env_name: str, user: str, password_env: str, default_password: str = "") -> str:
    explicit = os.environ.get(env_name, "").strip()
    if explicit:
        return explicit
    host = os.environ.get("KNOWLEDGE_DB_HOST", "127.0.0.1")
    port = os.environ.get("KNOWLEDGE_DB_PORT", "5432")
    name = os.environ.get("KNOWLEDGE_DB_NAME", "knowledge_hub")
    password = os.environ.get(password_env, default_password)
    role = os.environ.get(f"{env_name}_USER", user)
    return build_dsn(role, password, host, port, name)


def load_settings(*, retrieval_only: bool = False) -> Settings:
    load_env(retrieval_only=retrieval_only)
    library_raw = os.environ.get("KNOWLEDGE_LIBRARY_PATH", "").strip()
    library_path = Path(library_raw).expanduser() if library_raw else None
    consumer = os.environ.get("KNOWLEDGE_CONSUMER_CLASS", "unknown").strip().lower()
    if consumer not in {"local", "remote", "unknown"}:
        raise ConfigError("KNOWLEDGE_CONSUMER_CLASS must be local, remote, or unknown")
    fts = os.environ.get("KNOWLEDGE_FTS_CONFIG", "simple").strip().lower() or "simple"
    if fts not in FTS_CONFIGS:
        raise ConfigError("KNOWLEDGE_FTS_CONFIG is not a supported text-search configuration")
    transport = os.environ.get("KNOWLEDGE_MCP_TRANSPORT", "stdio").strip()
    if transport not in {"stdio", "streamable-http", "http"}:
        raise ConfigError("KNOWLEDGE_MCP_TRANSPORT must be stdio or streamable-http")
    try:
        default_domains = packaged_config_path("domains.json")
        default_clients = packaged_config_path("clients.example.json")
        default_policy = packaged_config_path("retrieval-policy.example.json")
    except ResourceError as exc:
        raise ConfigError(str(exc)) from exc
    catalog = _optional_path("KNOWLEDGE_CATALOG_PATH")
    domains = _optional_path("KNOWLEDGE_DOMAINS_PATH", default_domains)
    clients = _optional_path("KNOWLEDGE_CLIENTS_PATH", default_clients)
    search_default = _int("KNOWLEDGE_SEARCH_LIMIT_DEFAULT", 6, minimum=1, maximum=50)
    search_max = _int("KNOWLEDGE_SEARCH_LIMIT_MAX", 12, minimum=1, maximum=50)
    if search_default > search_max:
        raise ConfigError("KNOWLEDGE_SEARCH_LIMIT_DEFAULT cannot exceed KNOWLEDGE_SEARCH_LIMIT_MAX")
    passage_max = _int("KNOWLEDGE_PASSAGE_MAX_CHARS", 1400, minimum=200, maximum=8000)
    passage_overlap = _int("KNOWLEDGE_PASSAGE_OVERLAP", 180, minimum=0, maximum=1000)
    if passage_overlap >= passage_max:
        raise ConfigError("KNOWLEDGE_PASSAGE_OVERLAP must be smaller than KNOWLEDGE_PASSAGE_MAX_CHARS")
    return Settings(
        retrieve_dsn=_dsn("KNOWLEDGE_RETRIEVE_DSN", "kh_retrieve", "KNOWLEDGE_RETRIEVE_PASSWORD"),
        ingest_dsn=_dsn("KNOWLEDGE_INGEST_DSN", "kh_ingest", "KNOWLEDGE_INGEST_PASSWORD"),
        migrator_dsn=_dsn("KNOWLEDGE_MIGRATOR_DSN", "kh_migrator", "KNOWLEDGE_MIGRATOR_PASSWORD"),
        db_timeout_seconds=_int("KNOWLEDGE_DB_TIMEOUT_SECONDS", 10, minimum=1, maximum=120),
        statement_timeout_ms=_int("KNOWLEDGE_DB_STATEMENT_TIMEOUT_MS", 8000, minimum=100, maximum=120000),
        library_path=library_path,
        search_limit_default=search_default,
        search_limit_max=search_max,
        excerpt_chars=_int("KNOWLEDGE_EXCERPT_CHARS", 700, minimum=40, maximum=4000),
        read_context_max=_int("KNOWLEDGE_READ_CONTEXT_MAX", 2, minimum=0, maximum=8),
        read_chars_max=_int("KNOWLEDGE_READ_CHARS_MAX", 6000, minimum=40, maximum=20000),
        source_diversity=_int("KNOWLEDGE_SOURCE_DIVERSITY", 3, minimum=1, maximum=20),
        query_max_chars=_int("KNOWLEDGE_QUERY_MAX_CHARS", 400, minimum=16, maximum=2000),
        filter_max_count=_int("KNOWLEDGE_FILTER_MAX_COUNT", 20, minimum=1, maximum=100),
        consumer_class=consumer,
        client_id=os.environ.get("KNOWLEDGE_CLIENT_ID", "").strip(),
        mcp_transport=transport,
        mcp_host=os.environ.get("KNOWLEDGE_MCP_HOST", "127.0.0.1"),
        mcp_port=_int("KNOWLEDGE_MCP_PORT", 8765, minimum=1, maximum=65535),
        mcp_token=os.environ.get("KNOWLEDGE_MCP_TOKEN", "").strip(),
        mcp_allowed_origins=_csv("KNOWLEDGE_MCP_ALLOWED_ORIGINS") or ("http://127.0.0.1", "http://localhost"),
        mcp_allow_non_loopback=_bool("KNOWLEDGE_MCP_ALLOW_NON_LOOPBACK", False),
        fetch_enabled=_bool("KNOWLEDGE_FETCH_ENABLED", False),
        fetch_timeout_seconds=_int("KNOWLEDGE_FETCH_TIMEOUT_SECONDS", 8, minimum=1, maximum=60),
        fetch_max_bytes=_int("KNOWLEDGE_FETCH_MAX_BYTES", 400000, minimum=1024, maximum=2_000_000),
        cache_ttl_seconds=_int("KNOWLEDGE_CACHE_TTL_SECONDS", 86400, minimum=0, maximum=604800),
        log_level=os.environ.get("KNOWLEDGE_LOG_LEVEL", "INFO"),
        log_queries=_bool("KNOWLEDGE_LOG_QUERIES", False),
        domains_path=domains or default_domains,
        catalog_path=catalog,
        clients_path=clients or default_clients,
        retrieval_policy_path=default_policy,
        documentation_provider_enabled=_bool("KNOWLEDGE_DOCUMENTATION_PROVIDER", False),
        fts_config=fts,
        passage_max_chars=passage_max,
        passage_overlap=passage_overlap,
        max_file_bytes=_int("KNOWLEDGE_MAX_FILE_BYTES", 50_000_000, minimum=1024, maximum=500_000_000),
        max_pages=_int("KNOWLEDGE_MAX_PAGES", 2000, minimum=1, maximum=20000),
        max_passages=_int("KNOWLEDGE_MAX_PASSAGES", 20000, minimum=1, maximum=200000),
        max_batch_files=_int("KNOWLEDGE_MAX_BATCH_FILES", 500, minimum=1, maximum=10000),
        extract_timeout_seconds=_int("KNOWLEDGE_EXTRACT_TIMEOUT_SECONDS", 120, minimum=5, maximum=1800),
        ingest_exclude_dirs=_csv("KNOWLEDGE_INGEST_EXCLUDE_DIRS"),
        ingest_exclude_files=_csv("KNOWLEDGE_INGEST_EXCLUDE_FILES"),
        require_library=_bool("KNOWLEDGE_REQUIRE_LIBRARY", True),
    )


def load_json(path: Path) -> Any:
    with path.open(encoding="utf-8") as handle:
        return json.load(handle)


def load_packaged_json(name: str) -> Any:
    return json.loads(read_text(config_file(name)))
