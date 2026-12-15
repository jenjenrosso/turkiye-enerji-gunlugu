"""Authenticated endpoints: /auth/sync, /me/favorites and /me/alerts."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_identity, get_current_user, get_session
from app.api.v1.common import as_utc
from app.core.constants import ALERT_OPERATORS
from app.services.alert_engine import OPERATOR_LABELS
from app.core.security import VerifiedIdentity
from app.models import District, PowerPlant, Province, User, UserAlert, UserFavorite
from app.schemas.api import (
    AlertCreateRequest,
    AlertItem,
    AlertsResponse,
    AlertUpdateRequest,
    DeleteResponse,
    FavoriteCreateRequest,
    FavoriteItem,
    FavoritesResponse,
    UserSyncRequest,
    UserSyncResponse,
)

router = APIRouter(tags=["auth-me"])

FavoriteEntityType = Literal["plant", "province", "district"]


# ---------------------------------------------------------------------------
# Auth sync
# ---------------------------------------------------------------------------
@router.post(
    "/auth/sync",
    response_model=UserSyncResponse,
    summary="Google Sign-In sonrası kullanıcı ve FCM token senkronizasyonu",
    description="Firebase ID token'ı (Authorization: Bearer) doğrulanır; kullanıcı kaydı oluşturulur/güncellenir ve FCM token kaydedilir.",
)
async def auth_sync(
    body: UserSyncRequest,
    identity: VerifiedIdentity = Depends(get_current_identity),
    session: AsyncSession = Depends(get_session),
) -> UserSyncResponse:
    user = (await session.execute(select(User).where(User.firebase_uid == identity.uid))).scalar_one_or_none()
    if user is None:
        user = User(firebase_uid=identity.uid, email=identity.email, display_name=identity.display_name)
        session.add(user)
    if body.email:
        user.email = body.email.strip()[:320]
    elif identity.email and not user.email:
        user.email = identity.email
    if body.display_name:
        user.display_name = body.display_name.strip()[:160]
    elif identity.display_name and not user.display_name:
        user.display_name = identity.display_name
    if body.fcm_token is not None:
        user.fcm_token = body.fcm_token.strip() or None
    await session.commit()
    await session.refresh(user)
    return UserSyncResponse(
        id=user.id,
        firebase_uid=user.firebase_uid,
        email=user.email,
        display_name=user.display_name,
        has_fcm_token=bool(user.fcm_token),
        created_at=as_utc(user.created_at),
    )


# ---------------------------------------------------------------------------
# Favorites
# ---------------------------------------------------------------------------
async def _favorite_to_item(session: AsyncSession, favorite: UserFavorite) -> FavoriteItem:
    name: str | None = None
    detail: str | None = None
    if favorite.entity_type == "plant":
        plant = await session.get(PowerPlant, favorite.entity_id)
        if plant is not None:
            name = plant.name
            detail = " · ".join(part for part in (plant.fuel_type, plant.organization_name) if part)
    elif favorite.entity_type == "province":
        province = await session.get(Province, favorite.entity_id)
        if province is not None:
            name = province.name
            detail = province.region
    elif favorite.entity_type == "district":
        district = await session.get(District, favorite.entity_id)
        if district is not None:
            name = district.name
            parent = await session.get(Province, district.province_id)
            detail = parent.name if parent is not None else None
    return FavoriteItem(
        entity_type=favorite.entity_type,
        entity_id=favorite.entity_id,
        name=name,
        detail=detail,
        created_at=as_utc(favorite.created_at),
    )


async def _ensure_entity_exists(session: AsyncSession, entity_type: str, entity_id: int) -> None:
    model = {"plant": PowerPlant, "province": Province, "district": District}.get(entity_type)
    if model is None:
        raise HTTPException(status_code=422, detail=f"Geçersiz entity_type: {entity_type!r}")
    if await session.get(model, entity_id) is None:
        raise HTTPException(status_code=404, detail=f"Favori hedefi bulunamadı: {entity_type} #{entity_id}")


@router.get("/me/favorites", response_model=FavoritesResponse, summary="Kullanıcının favori santral / il / ilçeleri")
async def list_favorites(
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> FavoritesResponse:
    favorites = (
        await session.execute(
            select(UserFavorite)
            .where(UserFavorite.user_id == user.id)
            .order_by(UserFavorite.created_at.desc(), UserFavorite.entity_type.asc(), UserFavorite.entity_id.asc())
        )
    ).scalars().all()
    items = [await _favorite_to_item(session, favorite) for favorite in favorites]
    return FavoritesResponse(count=len(items), items=items)


@router.post(
    "/me/favorites",
    response_model=FavoriteItem,
    status_code=status.HTTP_201_CREATED,
    summary="Favori ekle (idempotent)",
)
async def add_favorite(
    body: FavoriteCreateRequest,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> FavoriteItem:
    await _ensure_entity_exists(session, body.entity_type, body.entity_id)
    favorite = (
        await session.execute(
            select(UserFavorite).where(
                UserFavorite.user_id == user.id,
                UserFavorite.entity_type == body.entity_type,
                UserFavorite.entity_id == body.entity_id,
            )
        )
    ).scalar_one_or_none()
    if favorite is None:
        favorite = UserFavorite(user_id=user.id, entity_type=body.entity_type, entity_id=body.entity_id)
        session.add(favorite)
        await session.commit()
        await session.refresh(favorite)
    return await _favorite_to_item(session, favorite)


@router.delete("/me/favorites/{entity_type}/{entity_id}", response_model=DeleteResponse, summary="Favori kaldır")
async def delete_favorite(
    entity_type: FavoriteEntityType,
    entity_id: int,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> DeleteResponse:
    favorite = (
        await session.execute(
            select(UserFavorite).where(
                UserFavorite.user_id == user.id,
                UserFavorite.entity_type == entity_type,
                UserFavorite.entity_id == entity_id,
            )
        )
    ).scalar_one_or_none()
    if favorite is None:
        raise HTTPException(status_code=404, detail="Favori bulunamadı.")
    await session.delete(favorite)
    await session.commit()
    return DeleteResponse(deleted=True)


# ---------------------------------------------------------------------------
# Alerts
# ---------------------------------------------------------------------------
def _alert_label(rule: UserAlert) -> str:
    if rule.alert_type == "ptf_tomorrow_published":
        return "Yarınki PTF açıklandığında bildir"
    if rule.alert_type == "ptf_threshold":
        op = OPERATOR_LABELS.get(rule.operator or "", rule.operator or "")
        return f"PTF {op} {rule.threshold_value:g} TL/MWh olduğunda"
    if rule.alert_type == "smf_threshold":
        op = OPERATOR_LABELS.get(rule.operator or "", rule.operator or "")
        return f"SMF {op} {rule.threshold_value:g} TL/MWh olduğunda"
    if rule.alert_type == "plant_pms_outage":
        return f"Santral PMS arıza/bakım bildirimi (santral #{rule.target_id})"
    if rule.alert_type == "wind_threshold":
        threshold = rule.threshold_value if rule.threshold_value is not None else 25.0
        location = f"{rule.target_type or 'province'} #{rule.target_id}"
        return f"100m rüzgar ≥ {threshold:g} m/s olduğunda ({location})"
    return rule.alert_type


def _to_alert_item(rule: UserAlert) -> AlertItem:
    return AlertItem(
        id=rule.id,
        alert_type=rule.alert_type,
        target_id=rule.target_id,
        target_type=rule.target_type,
        threshold_value=rule.threshold_value,
        operator=rule.operator,
        is_enabled=bool(rule.is_enabled),
        last_triggered_at=as_utc(rule.last_triggered_at),
        label=_alert_label(rule),
    )


async def _validate_alert_fields(
    session: AsyncSession,
    alert_type: str,
    target_id: Any,
    target_type: Any,
    threshold_value: Any,
    operator: Any,
) -> tuple[int | None, str | None, float | None, str | None]:
    """Validate and normalise alert rule fields for the given ``alert_type``."""
    if alert_type == "ptf_tomorrow_published":
        return None, None, None, None

    if alert_type in ("ptf_threshold", "smf_threshold"):
        if threshold_value is None or operator is None:
            raise HTTPException(status_code=422, detail="Fiyat eşiği alarmları için threshold_value ve operator zorunludur.")
        if operator not in ALERT_OPERATORS:
            raise HTTPException(status_code=422, detail=f"Geçersiz operator: {operator!r} (gt, gte, lt, lte)")
        try:
            threshold = float(threshold_value)
        except (TypeError, ValueError) as exc:
            raise HTTPException(status_code=422, detail="threshold_value sayısal olmalıdır.") from exc
        if threshold <= 0 or threshold != threshold:
            raise HTTPException(status_code=422, detail="threshold_value pozitif olmalıdır.")
        return None, None, round(threshold, 4), str(operator)

    if alert_type == "plant_pms_outage":
        if target_id is None:
            raise HTTPException(status_code=422, detail="plant_pms_outage alarmı için target_id (power_plant_id) zorunludur.")
        plant = await session.get(PowerPlant, int(target_id))
        if plant is None:
            raise HTTPException(status_code=404, detail=f"Santral bulunamadı: id={target_id}")
        return int(target_id), "plant", None, None

    if alert_type == "wind_threshold":
        if target_id is None:
            raise HTTPException(status_code=422, detail="wind_threshold alarmı için target_id zorunludur.")
        loc_type = target_type or "province"
        if loc_type not in ("province", "district"):
            raise HTTPException(status_code=422, detail="target_type 'province' veya 'district' olmalıdır.")
        model = Province if loc_type == "province" else District
        if await session.get(model, int(target_id)) is None:
            raise HTTPException(status_code=404, detail=f"Konum bulunamadı: {loc_type} #{target_id}")
        threshold = None
        if threshold_value is not None:
            try:
                threshold = float(threshold_value)
            except (TypeError, ValueError) as exc:
                raise HTTPException(status_code=422, detail="threshold_value sayısal olmalıdır.") from exc
            if threshold <= 0 or threshold != threshold:
                raise HTTPException(status_code=422, detail="threshold_value pozitif olmalıdır.")
            threshold = round(threshold, 2)
        return int(target_id), loc_type, threshold, None

    raise HTTPException(status_code=422, detail=f"Geçersiz alert_type: {alert_type!r}")


async def _get_owned_alert(session: AsyncSession, user: User, alert_id: int) -> UserAlert:
    rule = (
        await session.execute(select(UserAlert).where(UserAlert.id == alert_id, UserAlert.user_id == user.id))
    ).scalar_one_or_none()
    if rule is None:
        raise HTTPException(status_code=404, detail=f"Alarm bulunamadı: id={alert_id}")
    return rule


@router.get("/me/alerts", response_model=AlertsResponse, summary="Kullanıcının push alarm kuralları")
async def list_alerts(
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> AlertsResponse:
    rules = (
        await session.execute(select(UserAlert).where(UserAlert.user_id == user.id).order_by(UserAlert.id.asc()))
    ).scalars().all()
    items = [_to_alert_item(rule) for rule in rules]
    return AlertsResponse(count=len(items), items=items)


@router.post(
    "/me/alerts",
    response_model=AlertItem,
    status_code=status.HTTP_201_CREATED,
    summary="Alarm kuralı oluştur",
    description=(
        "Türler: `ptf_tomorrow_published` (ek alan gerekmez), `ptf_threshold` / `smf_threshold` (threshold_value + operator), "
        "`plant_pms_outage` (target_id = santral id), `wind_threshold` (target_id = il/ilçe id, target_type = province|district, "
        "threshold_value opsiyonel; boşsa 25 m/s fırtına eşiği kullanılır)."
    ),
)
async def create_alert(
    body: AlertCreateRequest,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> AlertItem:
    target_id, target_type, threshold_value, operator = await _validate_alert_fields(
        session, body.alert_type, body.target_id, body.target_type, body.threshold_value, body.operator
    )
    rule = UserAlert(
        user_id=user.id,
        alert_type=body.alert_type,
        target_id=target_id,
        target_type=target_type,
        threshold_value=threshold_value,
        operator=operator,
        is_enabled=bool(body.is_enabled),
    )
    session.add(rule)
    await session.commit()
    await session.refresh(rule)
    return _to_alert_item(rule)


@router.patch("/me/alerts/{alert_id}", response_model=AlertItem, summary="Alarm kuralını güncelle / aç-kapat")
async def update_alert(
    alert_id: int,
    body: AlertUpdateRequest,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> AlertItem:
    rule = await _get_owned_alert(session, user, alert_id)
    data = body.model_dump(exclude_unset=True)
    target_id = data.get("target_id", rule.target_id)
    target_type = data.get("target_type", rule.target_type)
    threshold_value = data.get("threshold_value", rule.threshold_value)
    operator = data.get("operator", rule.operator)
    validated = await _validate_alert_fields(session, rule.alert_type, target_id, target_type, threshold_value, operator)
    rule.target_id, rule.target_type, rule.threshold_value, rule.operator = validated
    if "is_enabled" in data and data["is_enabled"] is not None:
        rule.is_enabled = bool(data["is_enabled"])
    await session.commit()
    await session.refresh(rule)
    return _to_alert_item(rule)


@router.delete("/me/alerts/{alert_id}", response_model=DeleteResponse, summary="Alarm kuralını sil")
async def delete_alert(
    alert_id: int,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> DeleteResponse:
    rule = await _get_owned_alert(session, user, alert_id)
    await session.delete(rule)
    await session.commit()
    return DeleteResponse(deleted=True)
