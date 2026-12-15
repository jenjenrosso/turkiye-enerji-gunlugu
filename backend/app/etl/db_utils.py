"""Small database helpers shared by ETL tasks and importers."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.etl.time_utils import chunked


def dialect_name(session: AsyncSession) -> str:
    """Return the SQL dialect name behind an async session (``postgresql`` / ``sqlite``)."""
    return session.get_bind().dialect.name


async def upsert_rows(
    session: AsyncSession,
    model: Any,
    rows: Sequence[dict[str, Any]],
    *,
    index_elements: Sequence[str],
    update_columns: Sequence[str] | None = None,
    batch_size: int = 300,
) -> int:
    """Dialect-aware ``INSERT ... ON CONFLICT DO UPDATE`` for PostgreSQL and SQLite.

    * Rows are de-duplicated on ``index_elements`` (last row wins) because
      PostgreSQL rejects an ``ON CONFLICT DO UPDATE`` that touches the same row
      twice in one statement.
    * All rows must share the same keys (missing optional columns should be
      present with ``None`` explicitly, or omitted with a matching server default
      / column default on every row).
    * When ``update_columns`` is ``None`` every non-key column is updated.
    """
    if not rows:
        return 0
    dialect = dialect_name(session)
    if dialect == "postgresql":
        insert_fn = pg_insert
    elif dialect == "sqlite":
        insert_fn = sqlite_insert
    else:  # pragma: no cover - unsupported dialect guard
        raise NotImplementedError(f"upsert_rows does not support dialect '{dialect}'")

    key_sets = {frozenset(row.keys()) for row in rows}
    if len(key_sets) > 1:
        raise ValueError(f"upsert_rows({model.__name__}): all rows must have identical keys")

    deduped: dict[tuple[Any, ...], dict[str, Any]] = {}
    for row in rows:
        deduped[tuple(row.get(name) for name in index_elements)] = row
    unique_rows = list(deduped.values())

    all_columns = [column.name for column in model.__table__.columns]
    if update_columns is None:
        update_cols = [name for name in all_columns if name not in set(index_elements)]
    else:
        update_cols = list(update_columns)

    total = 0
    for chunk in chunked(unique_rows, batch_size):
        stmt = insert_fn(model).values(chunk)
        key_columns = [getattr(model, name) for name in index_elements]
        if update_cols:
            stmt = stmt.on_conflict_do_update(
                index_elements=key_columns,
                set_={name: getattr(stmt.excluded, name) for name in update_cols},
            )
        else:
            stmt = stmt.on_conflict_do_nothing(index_elements=key_columns)
        await session.execute(stmt)
        total += len(chunk)
    return total
