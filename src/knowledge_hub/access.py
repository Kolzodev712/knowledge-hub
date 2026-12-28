"""Authoritative consumer access policy for retrieval operations."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from knowledge_hub.config import Settings, load_json

CLIENT_ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,80}$")
COLLECTION_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,80}$")
RESERVED_CLIENT_IDS = {
    "operator",
    "unknown",
    "admin",
    "administrator",
    "migrator",
    "ingest",
    "retrieve",
    "kh_migrator",
    "kh_ingest",
    "kh_retrieve",
}
DISCLOSURE_POLICIES = {"LOCAL_ONLY", "APPROVED_REMOTE_CONTEXT", "RESTRICTED"}
ELIGIBLE_SOURCE_STATUSES = {"indexed"}
NOT_FOUND = "Resource not found"


class AccessError(ValueError):
    """Raised when a consumer is not authorized for a resource."""


@dataclass(frozen=True)
class ClientProfile:
    client_id: str
    allowed_collections: tuple[str, ...]
    external_model_disclosure: bool = False
    local_inference: bool = False
    allow_export: bool = False
    search_limit_max: int | None = None
    read_chars_max: int | None = None
    permitted_disclosure: tuple[str, ...] = field(default_factory=tuple)
    administrative: bool = False

    @property
    def is_operator(self) -> bool:
        return self.administrative

    @property
    def inference_authorized(self) -> bool:
        return self.local_inference or self.external_model_disclosure


def operator_profile() -> ClientProfile:
    return ClientProfile(
        client_id="operator",
        allowed_collections=(),
        external_model_disclosure=False,
        local_inference=True,
        allow_export=True,
        permitted_disclosure=("LOCAL_ONLY", "APPROVED_REMOTE_CONTEXT", "RESTRICTED"),
        administrative=True,
    )


def unknown_profile() -> ClientProfile:
    return ClientProfile(
        client_id="unknown",
        allowed_collections=(),
        external_model_disclosure=False,
        local_inference=False,
        allow_export=False,
        permitted_disclosure=(),
    )


def _strict_bool(value: Any, field: str) -> bool:
    if isinstance(value, bool):
        return value
    raise AccessError(f"{field} must be a boolean")


def _optional_limit(value: Any, field: str, *, minimum: int, maximum: int) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise AccessError(f"{field} must be an integer")
    if value < minimum or value > maximum:
        raise AccessError(f"{field} is outside the allowed range")
    return value


def parse_client_profile(item: dict[str, Any]) -> ClientProfile:
    if not isinstance(item, dict):
        raise AccessError("Each client profile must be an object")
    client_id = str(item.get("client_id") or "").strip()
    if not CLIENT_ID_RE.match(client_id):
        raise AccessError("client_id must be a lowercase identifier")
    if client_id in RESERVED_CLIENT_IDS:
        raise AccessError(f"Reserved client identifier: {client_id}")
    raw_collections = item.get("allowed_collections")
    if raw_collections is None:
        collections: tuple[str, ...] = ()
    elif not isinstance(raw_collections, list):
        raise AccessError("allowed_collections must be a list")
    else:
        parsed: list[str] = []
        for value in raw_collections:
            collection_id = str(value).strip()
            if collection_id == "*":
                raise AccessError("Wildcard collection access is not supported")
            if not COLLECTION_ID_RE.match(collection_id):
                raise AccessError("allowed_collections contains an invalid collection identifier")
            parsed.append(collection_id)
        collections = tuple(parsed)
    disclosure_raw = item.get("permitted_disclosure") or []
    if not isinstance(disclosure_raw, list):
        raise AccessError("permitted_disclosure must be a list")
    disclosure = tuple(str(value).upper() for value in disclosure_raw)
    if any(value not in DISCLOSURE_POLICIES for value in disclosure):
        raise AccessError("permitted_disclosure contains an invalid policy")
    return ClientProfile(
        client_id=client_id,
        allowed_collections=collections,
        external_model_disclosure=_strict_bool(item.get("external_model_disclosure", False), "external_model_disclosure"),
        local_inference=_strict_bool(item.get("local_inference", False), "local_inference"),
        allow_export=_strict_bool(item.get("allow_export", False), "allow_export"),
        search_limit_max=_optional_limit(item.get("search_limit_max"), "search_limit_max", minimum=1, maximum=50),
        read_chars_max=_optional_limit(item.get("read_chars_max"), "read_chars_max", minimum=40, maximum=20000),
        permitted_disclosure=disclosure,
    )


def load_client_profiles(settings: Settings) -> dict[str, ClientProfile]:
    path = settings.clients_path
    if not path.is_file():
        return {}
    payload = load_json(path)
    records = payload["clients"] if isinstance(payload, dict) else payload
    if not isinstance(records, list):
        raise AccessError("Client configuration must contain a clients list")
    profiles: dict[str, ClientProfile] = {}
    for item in records:
        profile = parse_client_profile(item)
        if profile.client_id in profiles:
            raise AccessError(f"Duplicate client identifier: {profile.client_id}")
        profiles[profile.client_id] = profile
    return profiles


def resolve_client(settings: Settings, *, operator: bool = False, client_id: str | None = None) -> ClientProfile:
    if operator:
        return operator_profile()
    requested = (client_id or settings.client_id or "").strip()
    if not requested:
        return unknown_profile()
    if requested in RESERVED_CLIENT_IDS:
        return unknown_profile()
    try:
        profiles = load_client_profiles(settings)
    except AccessError:
        return unknown_profile()
    return profiles.get(requested, unknown_profile())


def authorized_collections(profile: ClientProfile, requested: list[str] | None = None) -> list[str] | None:
    """Return the collection intersection, or None for administrative unrestricted access."""
    if profile.is_operator:
        return requested
    allowed = list(profile.allowed_collections)
    if not allowed or not profile.inference_authorized:
        return []
    if requested is None:
        return allowed
    allowed_set = set(allowed)
    return [item for item in requested if item in allowed_set]


def visible_collections(profile: ClientProfile, memberships: list[str] | tuple[str, ...] | None) -> list[str]:
    values = [str(item) for item in (memberships or [])]
    if profile.is_operator:
        return values
    allowed = set(profile.allowed_collections)
    return [item for item in values if item in allowed]


def source_visible(profile: ClientProfile, source: dict[str, Any], memberships: list[str] | None = None) -> bool:
    status = str(source.get("status") or source.get("source_status") or "").lower()
    if status == "retired":
        return False
    if profile.is_operator:
        return True
    if not profile.inference_authorized:
        return False
    if status not in ELIGIBLE_SOURCE_STATUSES and status != "indexed":
        # Source rows use status=indexed after a successful import. Version rows are checked separately.
        if str(source.get("source_status") or source.get("status") or "") != "indexed":
            return False
    collections = memberships
    if collections is None:
        raw = source.get("collections")
        collections = list(raw) if raw is not None else None
    if collections is not None:
        if not (set(collections) & set(profile.allowed_collections)):
            return False
    elif not profile.allowed_collections:
        return False
    if not bool(source.get("local_retrieval_permitted", True)):
        return False
    policy = str(source.get("disclosure_policy") or "LOCAL_ONLY").upper()
    if policy == "RESTRICTED":
        return False
    if profile.permitted_disclosure and policy not in profile.permitted_disclosure:
        return False
    if profile.external_model_disclosure or not profile.local_inference:
        return policy == "APPROVED_REMOTE_CONTEXT" and bool(source.get("external_disclosure_permitted"))
    return policy in {"LOCAL_ONLY", "APPROVED_REMOTE_CONTEXT"}


def source_disclosable(profile: ClientProfile, source: dict[str, Any]) -> bool:
    return source_visible(profile, source)


def access_sql(profile: ClientProfile, params: dict[str, Any], *, source_alias: str = "s") -> str:
    """Return a SQL predicate that hides unauthorized sources before ranking."""
    if profile.is_operator:
        return f"{source_alias}.status <> 'retired'"
    collections = authorized_collections(profile)
    if not collections:
        return "FALSE"
    clauses = [f"{source_alias}.status = 'indexed'"]
    clauses.append(
        f"""EXISTS (
            SELECT 1 FROM collection_sources cs
            WHERE cs.source_id = {source_alias}.source_id
              AND cs.collection_id = ANY(%(allowed_collections)s)
        )"""
    )
    params["allowed_collections"] = collections
    clauses.append(f"{source_alias}.local_retrieval_permitted IS TRUE")
    clauses.append(f"{source_alias}.disclosure_policy <> 'RESTRICTED'")
    if profile.external_model_disclosure or not profile.local_inference:
        clauses.append(f"{source_alias}.disclosure_policy = 'APPROVED_REMOTE_CONTEXT'")
        clauses.append(f"{source_alias}.external_disclosure_permitted IS TRUE")
    else:
        clauses.append(f"{source_alias}.disclosure_policy IN ('LOCAL_ONLY', 'APPROVED_REMOTE_CONTEXT')")
    if profile.permitted_disclosure:
        clauses.append(f"{source_alias}.disclosure_policy = ANY(%(permitted_disclosure)s)")
        params["permitted_disclosure"] = list(profile.permitted_disclosure)
    return " AND ".join(clauses)


def requires_current_edition(profile: ClientProfile) -> bool:
    """External-model clients may retrieve only the approved current edition."""
    if profile.is_operator:
        return False
    return bool(profile.external_model_disclosure or not profile.local_inference)


def version_statuses(profile: ClientProfile, *, current_only: bool = False) -> list[str]:
    if current_only or requires_current_edition(profile):
        return ["indexed"]
    return ["indexed", "historical"]


def effective_limit(profile: ClientProfile, requested: int | None, default: int, server_max: int) -> int:
    client_max = profile.search_limit_max or server_max
    ceiling = min(server_max, client_max)
    if requested is None:
        return min(default, ceiling)
    if isinstance(requested, bool) or not isinstance(requested, int):
        raise AccessError("limit must be an integer")
    if requested < 1 or requested > ceiling:
        raise AccessError(f"limit must be between 1 and {ceiling}")
    return requested


def effective_char_budget(profile: ClientProfile, server_max: int) -> int:
    if profile.read_chars_max is None:
        return server_max
    return min(server_max, profile.read_chars_max)
