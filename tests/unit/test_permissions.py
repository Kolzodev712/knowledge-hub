import pytest

from knowledge_hub.permissions import PermissionError, indexing_denied, normalize_permissions
from knowledge_hub.sources import match_catalog_file, normalize_relative_path
from pathlib import Path


def test_string_false_permission_is_rejected() -> None:
    with pytest.raises(PermissionError, match="boolean"):
        normalize_permissions({"indexing_permitted": "false"})


@pytest.mark.parametrize(
    "field",
    [
        "indexing_permitted",
        "local_retrieval_permitted",
        "external_disclosure_permitted",
        "shared_retrieval_permitted",
        "export_permitted",
    ],
)
@pytest.mark.parametrize("value", [None, "false", 0, 1, "true"])
def test_non_boolean_permission_values_are_rejected(field: str, value: object) -> None:
    with pytest.raises(PermissionError, match="boolean"):
        normalize_permissions({field: value})


def test_omitted_permission_fields_keep_documented_defaults() -> None:
    normalized = normalize_permissions({"title": "Example"})
    assert normalized["indexing_permitted"] is True
    assert normalized["local_retrieval_permitted"] is True
    assert normalized["external_disclosure_permitted"] is False
    assert normalized["shared_retrieval_permitted"] is False
    assert normalized["export_permitted"] is False


def test_indexing_denied_requires_actual_false() -> None:
    assert indexing_denied({"indexing_permitted": False}) is True
    assert indexing_denied({"indexing_permitted": True}) is False


def test_catalog_relative_path_is_exact() -> None:
    record = {"match": {"relative_path": "manuals/a.md"}}
    assert match_catalog_file(record, Path("manuals/a.md"), relative="manuals/a.md")
    assert not match_catalog_file(record, Path("backup/manuals/a.md"), relative="backup/manuals/a.md")
    assert normalize_relative_path("./manuals/a.md") == "manuals/a.md"
