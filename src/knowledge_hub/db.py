"""PostgreSQL connection helpers with timeouts and parameterized queries."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import psycopg
from psycopg.rows import dict_row

from knowledge_hub.config import Settings


class DatabaseError(RuntimeError):
    """Raised when the database cannot be reached or a query fails."""


def connect(dsn: str, settings: Settings) -> psycopg.Connection[Any]:
    try:
        conn = psycopg.connect(
            dsn,
            row_factory=dict_row,
            connect_timeout=settings.db_timeout_seconds,
        )
    except psycopg.Error as exc:
        raise DatabaseError("Database unavailable") from exc
    conn.execute(
        "SELECT set_config('statement_timeout', %s, false)",
        (str(settings.statement_timeout_ms),),
    )
    return conn


@contextmanager
def connection(dsn: str, settings: Settings) -> Iterator[psycopg.Connection[Any]]:
    conn = connect(dsn, settings)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def fetch_all(conn: psycopg.Connection[Any], sql: str, params: tuple[Any, ...] | dict[str, Any] = ()) -> list[dict[str, Any]]:
    with conn.cursor() as cur:
        cur.execute(sql, params)
        return list(cur.fetchall())


def fetch_one(conn: psycopg.Connection[Any], sql: str, params: tuple[Any, ...] | dict[str, Any] = ()) -> dict[str, Any] | None:
    with conn.cursor() as cur:
        cur.execute(sql, params)
        row = cur.fetchone()
        return dict(row) if row is not None else None


def execute(conn: psycopg.Connection[Any], sql: str, params: tuple[Any, ...] | dict[str, Any] = ()) -> None:
    with conn.cursor() as cur:
        cur.execute(sql, params)
