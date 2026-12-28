from knowledge_hub.extraction import _normalize_text


def test_nul_bytes_are_removed() -> None:
    assert "\x00" not in _normalize_text("alpha\x00beta")
