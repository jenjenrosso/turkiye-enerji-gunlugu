"""Optional Google Sign-In users, favorites and push alert rules."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    String,
    Text,
    func,
    true,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.constants import (
    ALERT_OPERATORS,
    ALERT_TYPES,
    FAVORITE_ENTITY_TYPES,
    sql_in,
)
from app.models.base import BIGINT, Base


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(BIGINT, primary_key=True, autoincrement=True)
    firebase_uid: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    display_name: Mapped[str | None] = mapped_column(String(160), nullable=True)
    fcm_token: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    favorites: Mapped[list["UserFavorite"]] = relationship(
        back_populates="user", cascade="all, delete-orphan", passive_deletes=True
    )
    alerts: Mapped[list["UserAlert"]] = relationship(
        back_populates="user", cascade="all, delete-orphan", passive_deletes=True
    )


class UserFavorite(Base):
    __tablename__ = "user_favorites"

    user_id: Mapped[int] = mapped_column(
        BIGINT, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    entity_type: Mapped[str] = mapped_column(String(16), primary_key=True)
    entity_id: Mapped[int] = mapped_column(BIGINT, primary_key=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    user: Mapped[User] = relationship(back_populates="favorites")

    __table_args__ = (
        CheckConstraint(sql_in("entity_type", FAVORITE_ENTITY_TYPES), name="entity_type_valid"),
        Index("ix_user_favorites_entity_type_entity_id", "entity_type", "entity_id"),
    )


class UserAlert(Base):
    __tablename__ = "user_alerts"

    id: Mapped[int] = mapped_column(BIGINT, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(
        BIGINT, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    alert_type: Mapped[str] = mapped_column(String(48), nullable=False)
    target_id: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    threshold_value: Mapped[float | None] = mapped_column(Float, nullable=True)
    operator: Mapped[str | None] = mapped_column(String(4), nullable=True)
    is_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=true())
    last_triggered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    user: Mapped[User] = relationship(back_populates="alerts")

    __table_args__ = (
        CheckConstraint(sql_in("alert_type", ALERT_TYPES), name="alert_type_valid"),
        CheckConstraint(
            f"operator IS NULL OR {sql_in('operator', ALERT_OPERATORS)}",
            name="operator_valid",
        ),
        Index("ix_user_alerts_user_id_is_enabled", "user_id", "is_enabled"),
        Index("ix_user_alerts_alert_type_is_enabled", "alert_type", "is_enabled"),
    )
