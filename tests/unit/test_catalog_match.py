from pathlib import Path

from knowledge_hub.sources import match_catalog_file


def test_filename_match_normalizes_plus_and_underscores() -> None:
    record = {"match": {"filename_contains": ["operating system concepts"], "suffixes": [".pdf"]}}
    assert match_catalog_file(record, Path("Example_Operating_System_Concepts_10e_2018.pdf"))
    handbook = {"match": {"filename_contains": ["operator handbook"], "suffixes": [".pdf"]}}
    assert match_catalog_file(handbook, Path("Example+Operator+Handbook.pdf"))
    path_record = {"match": {"relative_path": "manuals/a.md"}}
    assert match_catalog_file(path_record, Path("/library/manuals/a.md"), relative="manuals/a.md")
    assert not match_catalog_file(path_record, Path("/library/backup/manuals/a.md"), relative="backup/manuals/a.md")
