"""Declarative base, naming conventions and shared column types."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import BigInteger, Integer, MetaData
from sqlalchemy.orm import DeclarativeBase

# BIGINT on PostgreSQL, INTEGER on SQLite so autoincrement primary keys work in
# the lightweight SQLite test database as well.
BIGINT = BigInteger().with_variant(Integer(), "sqlite")

NAMING_CONVENTION: dict[str, str] = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


def utcnow() -> datetime:
    """Timezone-aware current UTC timestamp (Python-side default/onupdate)."""
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    """Common declarative base for all ORM models."""

    metadata = MetaData(naming_convention=NAMING_CONVENTION)
