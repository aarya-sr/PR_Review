from pathlib import Path

import psycopg
from psycopg.rows import dict_row

from app import config


SCHEMA = Path(__file__).resolve().parent.parent / "schema.sql"


async def query(sql: str, params: tuple = ()) -> list[dict]:
    """Run one statement in its own transaction and return any rows."""
    async with await psycopg.AsyncConnection.connect(
        config.DATABASE_URL,
        row_factory=dict_row
    ) as conn:
        cur = await conn.execute(sql, params)
        return await cur.fetchall() if cur.description else []


async def init() -> None:
    async with await psycopg.AsyncConnection.connect(
        config.DATABASE_URL
    ) as conn:
        await conn.execute("SELECT pg_advisory_xact_lock(1)")
        await conn.execute(SCHEMA.read_text())


async def log_event(
    review_id: int,
    agent: str,
    action: str,
    input_tokens: int = 0,
    output_tokens: int = 0,
    duration_ms: int = 0,
    detail: str | None = None
) -> None:
    await query(
        "INSERT INTO agent_events "
        "(review_id, agent, action, input_tokens, output_tokens, duration_ms, detail) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s)",
        (
            review_id,
            agent,
            action,
            input_tokens,
            output_tokens,
            duration_ms,
            detail
        ),
    )
