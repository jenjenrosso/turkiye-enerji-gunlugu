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
    UniqueConstraint,
    false,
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
    alert_logs: Mapped[list["AlertLog"]] = relationship(
        cascade="all, delete-orphan", passive_deletes=True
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
    # "province" | "district" for wind_threshold alerts, "plant" for plant_pms_outage.
    target_type: Mapped[str | None] = mapped_column(String(16), nullable=True)
    threshold_value: Mapped[float | None] = mapped_column(Float, nullable=True)
    operator: Mapped[str | None] = mapped_column(String(4), nullable=True)
    is_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=true())
    last_triggered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    user: Mapped[User] = relationship(back_populates="alerts")
    logs: Mapped[list["AlertLog"]] = relationship(
        back_populates="alert", cascade="all, delete-orphan", passive_deletes=True
    )

    __table_args__ = (
        CheckConstraint(sql_in("alert_type", ALERT_TYPES), name="alert_type_valid"),
        CheckConstraint(
            f"operator IS NULL OR {sql_in('operator', ALERT_OPERATORS)}",
            name="operator_valid",
        ),
        CheckConstraint(
            "target_type IS NULL OR target_type IN ('plant', 'province', 'district')",
            name="target_type_valid",
        ),
        Index("ix_user_alerts_user_id_is_enabled", "user_id", "is_enabled"),
        Index("ix_user_alerts_alert_type_is_enabled", "alert_type", "is_enabled"),
    )


class AlertLog(Base):
    """Delivery log for push notifications (dedupe + cooldown tracking)."""

    __tablename__ = "alert_logs"

    id: Mapped[int] = mapped_column(BIGINT, primary_key=True, autoincrement=True)
    alert_id: Mapped[int] = mapped_column(
        BIGINT, ForeignKey("user_alerts.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[int] = mapped_column(
        BIGINT, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    alert_type: Mapped[str] = mapped_column(String(48), nullable=False)
    dedupe_key: Mapped[str] = mapped_column(String(128), nullable=False)
    title: Mapped[str] = mapped_column(String(160), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    payload_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    sent_ok: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=false())
    error: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    alert: Mapped[UserAlert] = relationship(back_populates="logs")

    __table_args__ = (
        UniqueConstraint("alert_id", "dedupe_key", name="uq_alert_logs_alert_id_dedupe_key"),
        CheckConstraint(sql_in("alert_type", ALERT_TYPES), name="alert_type_valid"),
        Index("ix_alert_logs_alert_id_created_at", "alert_id", "created_at"),
        Index("ix_alert_logs_user_id_created_at", "user_id", "created_at"),
    )
