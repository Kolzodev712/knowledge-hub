from knowledge_hub.identifiers import extract_identifiers, query_identifiers


def test_extracts_technical_identifiers() -> None:
    text = "See std::sync::atomic::Ordering and tokio::select! plus E0277, HL204-WK-09 and BOMBA-SUR-08."
    found = extract_identifiers(text)
    joined = " ".join(found)
    assert "std::sync::atomic::Ordering" in joined
    assert "tokio::select!" in joined
    assert "E0277" in joined
    assert "HL204-WK-09" in joined
    assert "BOMBA-SUR-08" in joined


def test_query_identifiers_from_plain_symbol() -> None:
    assert "tokio::select!" in query_identifiers("tokio::select!")
