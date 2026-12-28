"""Administrative and retrieval CLI."""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path
from typing import Any

from knowledge_hub.collections import (
    CollectionError,
    assign_source,
    create_collection,
    inspect_collection,
    list_collections,
    remove_collection,
)
from knowledge_hub.config import ConfigError, load_settings
from knowledge_hub.db import DatabaseError
from knowledge_hub.diagnostics import doctor, format_doctor
from knowledge_hub.documentation import documentation_lookup
from knowledge_hub.extraction import ExtractionError
from knowledge_hub.ingestion import IngestionError, ingest_all, ingest_path, ingest_tree, set_external_disclosure
from knowledge_hub.lifecycle import purge_source, reactivate_source, retire_source
from knowledge_hub.mcp_server import run_server
from knowledge_hub.migrate import migrate, migration_status
from knowledge_hub.privacy import PrivacyError
from knowledge_hub.retrieval import RetrievalError, read_passage, search
from knowledge_hub.sources import SourceError, get_source, list_sources, load_catalog, load_domains, register_source
from knowledge_hub.status import knowledge_status


def main(argv: list[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    try:
        settings = load_settings(retrieval_only=args.command == "serve")
        logging.getLogger("pypdf").setLevel(logging.ERROR)
        return int(args.func(settings, args) or 0)
    except (
        ConfigError,
        DatabaseError,
        RetrievalError,
        SourceError,
        IngestionError,
        PrivacyError,
        ExtractionError,
        CollectionError,
    ) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="knowledge-hub")
    sub = parser.add_subparsers(dest="command", required=True)

    init = sub.add_parser("init", help="Validate configuration and print setup steps")
    init.set_defaults(func=cmd_init)

    mig = sub.add_parser("migrate", help="Apply database migrations")
    mig.set_defaults(func=cmd_migrate)

    doc = sub.add_parser("doctor", help="Run operational diagnostics")
    doc.add_argument("--json", action="store_true")
    doc.set_defaults(func=cmd_doctor)

    status = sub.add_parser("status", help="Show bounded service status")
    status.add_argument("--json", action="store_true")
    status.set_defaults(func=cmd_status)

    collection = sub.add_parser("collection", help="Manage collections")
    collection_sub = collection.add_subparsers(dest="collection_command", required=True)
    collection_create = collection_sub.add_parser("create")
    collection_create.add_argument("collection_id")
    collection_create.add_argument("--title")
    collection_create.add_argument("--description", default="")
    collection_create.set_defaults(func=cmd_collection_create)
    collection_list = collection_sub.add_parser("list")
    collection_list.set_defaults(func=cmd_collection_list)
    collection_inspect = collection_sub.add_parser("inspect")
    collection_inspect.add_argument("collection_id")
    collection_inspect.set_defaults(func=cmd_collection_inspect)
    collection_assign = collection_sub.add_parser("assign")
    collection_assign.add_argument("collection_id")
    collection_assign.add_argument("source_id")
    collection_assign.set_defaults(func=cmd_collection_assign)
    collection_remove = collection_sub.add_parser("remove")
    collection_remove.add_argument("collection_id")
    collection_remove.add_argument("--confirm", action="store_true")
    collection_remove.set_defaults(func=cmd_collection_remove)

    source = sub.add_parser("source", help="Register and inspect sources")
    source_sub = source.add_subparsers(dest="source_command", required=True)
    source_list = source_sub.add_parser("list")
    source_list.add_argument("--domain")
    source_list.add_argument("--collection")
    source_list.add_argument("--status")
    source_list.set_defaults(func=cmd_source_list)
    source_reg = source_sub.add_parser("register")
    source_reg.add_argument("record", help="JSON object or path to a JSON file")
    source_reg.set_defaults(func=cmd_source_register)
    source_inspect = source_sub.add_parser("inspect")
    source_inspect.add_argument("source_id")
    source_inspect.set_defaults(func=cmd_source_inspect)
    source_load = source_sub.add_parser("load-catalog")
    source_load.add_argument("--path")
    source_load.set_defaults(func=cmd_source_load)
    source_retire = source_sub.add_parser("retire")
    source_retire.add_argument("source_id")
    source_retire.add_argument("--confirm", action="store_true")
    source_retire.set_defaults(func=cmd_source_retire)
    source_reactivate = source_sub.add_parser("reactivate")
    source_reactivate.add_argument("source_id")
    source_reactivate.add_argument("--confirm", action="store_true")
    source_reactivate.set_defaults(func=cmd_source_reactivate)
    source_purge = source_sub.add_parser("purge")
    source_purge.add_argument("source_id")
    source_purge.add_argument("--confirm", action="store_true")
    source_purge.set_defaults(func=cmd_source_purge)
    source_disclose = source_sub.add_parser("disclose", help="Grant or revoke external-model disclosure")
    source_disclose.add_argument("source_id")
    source_disclose.add_argument("--permit", action="store_true")
    source_disclose.add_argument("--revoke", action="store_true")
    source_disclose.add_argument("--confirm", action="store_true")
    source_disclose.set_defaults(func=cmd_source_disclose)

    ingest = sub.add_parser("ingest", help="Ingest a file or directory")
    ingest.add_argument("path", nargs="?")
    ingest.add_argument("--all", action="store_true")
    ingest.add_argument("--collection")
    ingest.add_argument("--source-id")
    ingest.add_argument("--dry-run", action="store_true")
    ingest.add_argument("--force", action="store_true")
    ingest.set_defaults(func=cmd_ingest)

    reindex = sub.add_parser("reindex", help="Reprocess a registered source")
    reindex.add_argument("source_id")
    reindex.add_argument("--path", required=True)
    reindex.add_argument("--collection")
    reindex.add_argument("--dry-run", action="store_true")
    reindex.set_defaults(func=cmd_reindex)

    search_p = sub.add_parser("search", help="Search indexed passages")
    search_p.add_argument("query")
    search_p.add_argument("--collection", action="append")
    search_p.add_argument("--domain", action="append")
    search_p.add_argument("--tag", action="append")
    search_p.add_argument("--source-id", action="append")
    search_p.add_argument("--limit", type=int)
    search_p.set_defaults(func=cmd_search)

    read_p = sub.add_parser("read", help="Read a passage")
    read_p.add_argument("passage_id")
    read_p.add_argument("--before", type=int, default=0)
    read_p.add_argument("--after", type=int, default=0)
    read_p.set_defaults(func=cmd_read)

    evaluate = sub.add_parser("evaluate", help="Run the synthetic retrieval evaluation")
    evaluate.add_argument("--scenarios", default=None)
    evaluate.set_defaults(func=cmd_evaluate)

    lookup = sub.add_parser("docs", help="Documentation lookup is unavailable in this release")
    lookup.add_argument("--ecosystem")
    lookup.add_argument("--package")
    lookup.add_argument("--version")
    lookup.add_argument("--symbol")
    lookup.add_argument("--topic")
    lookup.add_argument("--source-id")
    lookup.set_defaults(func=cmd_docs)

    serve = sub.add_parser("serve", help="Start the read-only MCP server")
    serve.add_argument("--transport", choices=["stdio", "streamable-http"], default=None)
    serve.add_argument("--host")
    serve.add_argument("--port", type=int)
    serve.set_defaults(func=cmd_serve)
    return parser


def cmd_init(settings: Any, args: argparse.Namespace) -> int:
    print("Knowledge Hub configuration")
    print(f"  library: {settings.library_path or '(unset)'}")
    print("Next:")
    print("  1. Copy .env.example to .env and set secrets plus KNOWLEDGE_LIBRARY_PATH")
    print("  2. docker compose -f compose.yml -f compose.host-admin.yml up -d postgres")
    print("  3. knowledge-hub migrate")
    print("  4. knowledge-hub collection create personal")
    print("  5. knowledge-hub ingest /path/to/private/documents --collection personal --dry-run")
    print("  6. knowledge-hub ingest /path/to/private/documents --collection personal")
    print("  7. knowledge-hub serve --transport stdio")
    return 0


def cmd_migrate(settings: Any, args: argparse.Namespace) -> int:
    applied = migrate(settings)
    status = migration_status(settings)
    print(json.dumps({"applied": applied, "status": status}, indent=2))
    return 0


def cmd_doctor(settings: Any, args: argparse.Namespace) -> int:
    report = doctor(settings)
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(format_doctor(report))
    failed = any(item["status"] == "FAIL" for item in report["checks"])
    return 1 if failed else 0


def cmd_status(settings: Any, args: argparse.Namespace) -> int:
    report = knowledge_status(settings, include_admin=True, operator=True)
    print(json.dumps(report, indent=2, default=str))
    return 0 if report.get("availability") == "available" else 1


def cmd_collection_create(settings: Any, args: argparse.Namespace) -> int:
    print(json.dumps(create_collection(settings, args.collection_id, title=args.title, description=args.description), indent=2, default=str))
    return 0


def cmd_collection_list(settings: Any, args: argparse.Namespace) -> int:
    print(json.dumps(list_collections(settings, dsn=settings.ingest_dsn), indent=2, default=str))
    return 0


def cmd_collection_inspect(settings: Any, args: argparse.Namespace) -> int:
    print(json.dumps(inspect_collection(settings, args.collection_id, dsn=settings.ingest_dsn), indent=2, default=str))
    return 0


def cmd_collection_assign(settings: Any, args: argparse.Namespace) -> int:
    assign_source(settings, args.collection_id, args.source_id)
    print(json.dumps({"assigned": args.source_id, "collection": args.collection_id}))
    return 0


def cmd_collection_remove(settings: Any, args: argparse.Namespace) -> int:
    print(json.dumps(remove_collection(settings, args.collection_id, confirm=args.confirm)))
    return 0


def cmd_source_list(settings: Any, args: argparse.Namespace) -> int:
    rows = list_sources(
        settings,
        dsn=settings.ingest_dsn,
        domain=args.domain,
        collection=args.collection,
        status=args.status,
    )
    print(json.dumps(rows, indent=2, default=str))
    return 0


def cmd_source_register(settings: Any, args: argparse.Namespace) -> int:
    raw = args.record
    path = Path(raw)
    record = json.loads(path.read_text(encoding="utf-8") if path.is_file() else raw)
    source_id = register_source(settings, record)
    print(source_id)
    return 0


def cmd_source_inspect(settings: Any, args: argparse.Namespace) -> int:
    print(json.dumps(get_source(settings, args.source_id, dsn=settings.ingest_dsn), indent=2, default=str))
    return 0


def cmd_source_load(settings: Any, args: argparse.Namespace) -> int:
    path = Path(args.path) if args.path else None
    load_domains(settings)
    count = load_catalog(settings, path=path)
    print(json.dumps({"registered": count}))
    return 0


def cmd_source_retire(settings: Any, args: argparse.Namespace) -> int:
    retire_source(settings, args.source_id, confirm=args.confirm)
    print(f"retired {args.source_id}")
    return 0


def cmd_source_reactivate(settings: Any, args: argparse.Namespace) -> int:
    reactivate_source(settings, args.source_id, confirm=args.confirm)
    print(f"reactivated {args.source_id}")
    return 0


def cmd_source_purge(settings: Any, args: argparse.Namespace) -> int:
    print(json.dumps(purge_source(settings, args.source_id, confirm=args.confirm), indent=2))
    return 0


def cmd_source_disclose(settings: Any, args: argparse.Namespace) -> int:
    if args.permit == args.revoke:
        raise IngestionError("Choose exactly one of --permit or --revoke")
    print(json.dumps(set_external_disclosure(settings, args.source_id, permitted=args.permit, confirm=args.confirm), indent=2))
    return 0


def cmd_ingest(settings: Any, args: argparse.Namespace) -> int:
    if args.all:
        result = ingest_all(settings, collection=args.collection, dry_run=args.dry_run, force=args.force)
    elif args.path:
        target = Path(args.path)
        if target.is_dir():
            if not args.collection:
                raise IngestionError("Directory ingestion requires --collection")
            result = ingest_tree(
                settings,
                target,
                collection=args.collection,
                dry_run=args.dry_run,
                force=args.force,
            )
        else:
            result = ingest_path(
                settings,
                target,
                source_id=args.source_id,
                collection=args.collection,
                dry_run=args.dry_run,
                force=args.force,
            )
    else:
        raise IngestionError("Provide a path or --all")
    print(json.dumps(result, indent=2, default=str))
    if isinstance(result, dict) and result.get("failures"):
        return 1
    return 0


def cmd_reindex(settings: Any, args: argparse.Namespace) -> int:
    result = ingest_path(
        settings,
        Path(args.path),
        source_id=args.source_id,
        collection=args.collection,
        dry_run=args.dry_run,
        force=True,
    )
    print(json.dumps(result, indent=2, default=str))
    return 0


def cmd_search(settings: Any, args: argparse.Namespace) -> int:
    result = search(
        settings,
        args.query,
        collections=args.collection,
        domains=args.domain,
        tags=args.tag,
        source_ids=args.source_id,
        limit=args.limit,
        operator=True,
    )
    print(json.dumps(result, indent=2, default=str))
    return 0


def cmd_read(settings: Any, args: argparse.Namespace) -> int:
    result = read_passage(
        settings,
        args.passage_id,
        context_before=args.before,
        context_after=args.after,
        operator=True,
    )
    print(json.dumps(result, indent=2, default=str))
    return 0


def cmd_evaluate(settings: Any, args: argparse.Namespace) -> int:
    from knowledge_hub.evaluation import run_evaluation

    report = run_evaluation(settings, Path(args.scenarios) if args.scenarios else None)
    print(json.dumps(report, indent=2, default=str))
    return 0 if report.get("evaluation_status") == "passed" else 1


def cmd_docs(settings: Any, args: argparse.Namespace) -> int:
    result = documentation_lookup(
        settings,
        ecosystem=args.ecosystem,
        package=args.package,
        version=args.version,
        symbol=args.symbol,
        topic=args.topic,
        source_id=args.source_id,
        operator=True,
    )
    print(json.dumps(result, indent=2, default=str))
    return 0


def cmd_serve(settings: Any, args: argparse.Namespace) -> int:
    transport = args.transport or settings.mcp_transport
    host = args.host or settings.mcp_host
    port = args.port or settings.mcp_port
    run_server(settings, transport, host, port)
    return 0
