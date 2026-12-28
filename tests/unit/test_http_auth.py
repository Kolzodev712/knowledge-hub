from knowledge_hub.mcp_server import token_matches


def test_token_compare_rejects_mismatch_and_empty() -> None:
    assert token_matches("Bearer abcdefghijklmnop", "Bearer abcdefghijklmnop")
    assert not token_matches("Bearer abcdefghijklmnop", "Bearer abcdefghijklmnoq")
    assert not token_matches("", "Bearer abcdefghijklmnop")
    assert not token_matches("Bearer short", "Bearer abcdefghijklmnop")
