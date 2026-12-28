from pathlib import Path

import pytest

from knowledge_hub.access import (
    AccessError,
    effective_limit,
    load_client_profiles,
    parse_client_profile,
    resolve_client,
    source_visible,
)
from knowledge_hub.config import Settings


def test_string_false_is_rejected() -> None:
    with pytest.raises(AccessError, match="boolean"):
        parse_client_profile(
            {
                "client_id": "reader",
                "allowed_collections": ["manuals"],
                "local_inference": "false",
            }
        )


def test_reserved_and_duplicate_clients(tmp_path: Path) -> None:
    with pytest.raises(AccessError, match="Reserved"):
        parse_client_profile({"client_id": "operator", "allowed_collections": ["manuals"], "local_inference": True})
    path = tmp_path / "clients.json"
    path.write_text(
        '{"clients":[{"client_id":"reader","allowed_collections":["a"],"local_inference":true},'
        '{"client_id":"reader","allowed_collections":["b"],"local_inference":true}]}',
        encoding="utf-8",
    )

    class Dummy:
        clients_path = path

    with pytest.raises(AccessError, match="Duplicate"):
        load_client_profiles(Dummy())  # type: ignore[arg-type]


def test_wildcard_collections_are_rejected() -> None:
    with pytest.raises(AccessError, match="Wildcard"):
        parse_client_profile({"client_id": "reader", "allowed_collections": ["*"], "local_inference": True})


def test_remote_policy_does_not_override_explicit_denial() -> None:
    profile = parse_client_profile(
        {
            "client_id": "remote-reader",
            "allowed_collections": ["manuals"],
            "external_model_disclosure": True,
            "local_inference": False,
        }
    )
    source = {
        "status": "indexed",
        "disclosure_policy": "APPROVED_REMOTE_CONTEXT",
        "external_disclosure_permitted": False,
        "local_retrieval_permitted": True,
        "collections": ["manuals"],
    }
    assert source_visible(profile, source, ["manuals"]) is False


def test_operator_id_does_not_grant_privileges(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "clients.json"
    path.write_text('{"clients":[]}', encoding="utf-8")
    monkeypatch.setenv("KNOWLEDGE_CLIENTS_PATH", str(path))
    monkeypatch.setenv("KNOWLEDGE_CLIENT_ID", "operator")
    from knowledge_hub.config import load_settings

    settings = load_settings()
    profile = resolve_client(settings, client_id="operator")
    assert profile.is_operator is False
    assert profile.allowed_collections == ()


def test_default_limit_is_clamped_to_client_ceiling() -> None:
    profile = parse_client_profile(
        {
            "client_id": "tight-reader",
            "allowed_collections": ["manuals"],
            "local_inference": True,
            "search_limit_max": 2,
        }
    )
    assert effective_limit(profile, None, 6, 12) == 2
    with pytest.raises(AccessError, match="limit must be between"):
        effective_limit(profile, 3, 6, 12)
