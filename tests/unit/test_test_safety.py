import pytest

from tests.conftest import reject_external_admin_dsn


def test_external_admin_dsn_is_rejected() -> None:
    with pytest.raises(RuntimeError, match="disposable"):
        reject_external_admin_dsn("postgresql://postgres:secret@127.0.0.1:5432/knowledge_hub")


def test_absent_external_admin_dsn_is_allowed() -> None:
    reject_external_admin_dsn(None)
