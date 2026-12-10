# database/db_helpers.py
"""Database abstraction helpers supporting both PostgreSQL (asyncpg) and SQLite (aiosqlite)."""

from typing import Any, Dict, List, Optional, Sequence
import re


def is_postgres(conn: Any) -> bool:
    """Return True if the connection is an asyncpg PostgreSQL connection."""
    return hasattr(conn, "fetchrow")


def _convert_placeholders(query: str, pg: bool) -> str:
    """Convert $1, $2... placeholders to ? when running against SQLite."""
    if pg:
        return query
    return re.sub(r"\$\d+", "?", query)


def row_to_dict(row: Any) -> Optional[Dict[str, Any]]:
    """Convert an asyncpg.Record or aiosqlite.Row into a plain Python dict."""
    if row is None:
        return None
    if isinstance(row, dict):
        return row
    return dict(row)


async def db_fetchrow(conn: Any, query: str, *params: Any) -> Optional[Dict[str, Any]]:
    """Fetch a single row as a dict across PostgreSQL and SQLite."""
    pg = is_postgres(conn)
    sql = _convert_placeholders(query, pg)
    if pg:
        row = await conn.fetchrow(sql, *params)
        return row_to_dict(row)
    cursor = await conn.execute(sql, params)
    row = await cursor.fetchone()
    return row_to_dict(row)


async def db_fetch(conn: Any, query: str, *params: Any) -> List[Dict[str, Any]]:
    """Fetch multiple rows as a list of dicts across PostgreSQL and SQLite."""
    pg = is_postgres(conn)
    sql = _convert_placeholders(query, pg)
    if pg:
        rows = await conn.fetch(sql, *params)
        return [dict(r) for r in rows]
    cursor = await conn.execute(sql, params)
    rows = await cursor.fetchall()
    return [dict(r) for r in rows]


async def db_fetchval(conn: Any, query: str, *params: Any, default: Any = None) -> Any:
    """Fetch a single scalar value across PostgreSQL and SQLite."""
    pg = is_postgres(conn)
    sql = _convert_placeholders(query, pg)
    if pg:
        val = await conn.fetchval(sql, *params)
        return default if val is None else val
    cursor = await conn.execute(sql, params)
    row = await cursor.fetchone()
    if row is None:
        return default
    val = row[0]
    return default if val is None else val


async def db_execute(conn: Any, query: str, *params: Any) -> None:
    """Execute a write statement across PostgreSQL and SQLite."""
    pg = is_postgres(conn)
    sql = _convert_placeholders(query, pg)
    if pg:
        await conn.execute(sql, *params)
    else:
        await conn.execute(sql, params)
        await conn.commit()
