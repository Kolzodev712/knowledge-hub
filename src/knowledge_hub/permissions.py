"""Strict permission and metadata validation for registration and ingestion."""

from __future__ import annotations

from typing import Any

PERMISSION_FIELDS = (
    "indexing_permitted",
    "local_retrieval_permitted",
    "external_disclosure_permitted",
    "shared_retrieval_permitted",
    "export_permitted",
)
PERMISSION_DEFAULTS = {
    "indexing_permitted": True,
    "local_retrieval_permitted": True,
    "external_disclosure_permitted": False,
    "shared_retrieval_permitted": False,
    "export_permitted": False,
}
PRESERVED_FIELDS = (
    "title",
    "authors",
    "publisher",
    "source_type",
    "authority_type",
    "disclosure_policy",
    "canonical_url",
    "known_limitations",
    "rights_holder",
    "license_id",
    "license_url",
    "source_origin",
    "processing_basis",
    "retention_notes",
    "metadata_provenance",
    "identity_key",
    "edition_label",
    "edition_year",
    "revision_label",
    *PERMISSION_FIELDS,
)


class PermissionError(ValueError):
    """Raised when permission or metadata values are invalid."""


def strict_bool(value: Any, field: str) -> bool:
    if isinstance(value, bool):
        return value
    raise PermissionError(f"{field} must be a boolean")


def normalize_permissions(record: dict[str, Any], *, defaults: bool = True) -> dict[str, Any]:
    """Return a copy with validated permission fields.

    Only actual booleans are accepted. Omitted fields receive conservative defaults
    when defaults is True. External disclosure is never granted implicitly.
    """
    updated = dict(record)
    for field in PERMISSION_FIELDS:
        if field in updated:
            updated[field] = strict_bool(updated[field], field)
        elif defaults:
            updated[field] = PERMISSION_DEFAULTS[field]
    if defaults:
        updated.setdefault("disclosure_policy", "LOCAL_ONLY")
        if updated.get("external_disclosure_permitted") is True:
            policy = str(updated.get("disclosure_policy") or "LOCAL_ONLY").upper()
            if policy != "APPROVED_REMOTE_CONTEXT":
                updated["disclosure_policy"] = "APPROVED_REMOTE_CONTEXT"
        else:
            updated["external_disclosure_permitted"] = False
    return updated


def merge_omitted_metadata(record: dict[str, Any], existing: dict[str, Any]) -> dict[str, Any]:
    """Preserve omitted bibliographic and permission fields during partial updates."""
    merged = dict(record)
    for field in PRESERVED_FIELDS:
        if field not in merged:
            merged[field] = existing.get(field)
    if "domains" not in merged:
        merged["domains"] = list(existing.get("domains") or [])
    if "tags" not in merged:
        merged["tags"] = list(existing.get("tags") or [])
    return merged


def indexing_denied(record: dict[str, Any] | None) -> bool:
    if not record:
        return False
    value = record.get("indexing_permitted")
    if value is None:
        return False
    return strict_bool(value, "indexing_permitted") is False


def disclosure_granted(record: dict[str, Any] | None) -> bool:
    if not record:
        return False
    value = record.get("external_disclosure_permitted")
    if value is None:
        return False
    return strict_bool(value, "external_disclosure_permitted") is True
