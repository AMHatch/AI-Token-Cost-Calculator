"""Pricing database access: upserts, overrides, and model-name resolution."""
import logging
from typing import Optional

from sqlmodel import Session, select

from ..models import (
    SOURCE_MANUAL_OVERRIDE,
    ModelAlias,
    ModelPrice,
    utcnow,
)
from .fetchers.base import PriceRecord

log = logging.getLogger(__name__)


def list_prices(session: Session) -> list[ModelPrice]:
    return list(session.exec(select(ModelPrice).order_by(ModelPrice.provider, ModelPrice.model_id)))


def get_price(session: Session, provider: str, model_id: str) -> Optional[ModelPrice]:
    return session.exec(
        select(ModelPrice).where(ModelPrice.provider == provider, ModelPrice.model_id == model_id)
    ).first()


def get_price_by_id(session: Session, price_id: int) -> Optional[ModelPrice]:
    return session.get(ModelPrice, price_id)


def upsert_records(session: Session, records: list[PriceRecord]) -> int:
    """Insert or update fetched prices. Pinned (manually overridden) rows are
    never clobbered by automated refresh."""
    updated = 0
    for record in records:
        existing = get_price(session, record.provider, record.model_id)
        if existing is None:
            session.add(ModelPrice(**record.model_dump(), fetched_at=utcnow()))
            updated += 1
            continue
        if existing.pinned:
            log.info("skipping pinned price %s/%s", record.provider, record.model_id)
            continue
        existing.display_name = record.display_name
        existing.input_per_1m = record.input_per_1m
        existing.output_per_1m = record.output_per_1m
        existing.cached_input_per_1m = record.cached_input_per_1m
        existing.cache_write_per_1m = record.cache_write_per_1m
        if record.context_window is not None:
            existing.context_window = record.context_window
        existing.source_type = record.source_type
        existing.source_ref = record.source_ref
        existing.fetched_at = utcnow()
        session.add(existing)
        updated += 1
    session.commit()
    return updated


def apply_override(
    session: Session,
    price_id: int,
    *,
    input_per_1m: Optional[float] = None,
    output_per_1m: Optional[float] = None,
    cached_input_per_1m: Optional[float] = None,
    cache_write_per_1m: Optional[float] = None,
    pinned: bool = True,
) -> Optional[ModelPrice]:
    """Manually correct a price. Marks the row pinned so refreshes don't clobber
    it without explicit un-pinning."""
    price = session.get(ModelPrice, price_id)
    if price is None:
        return None
    if input_per_1m is not None:
        price.input_per_1m = input_per_1m
    if output_per_1m is not None:
        price.output_per_1m = output_per_1m
    if cached_input_per_1m is not None:
        price.cached_input_per_1m = cached_input_per_1m
    if cache_write_per_1m is not None:
        price.cache_write_per_1m = cache_write_per_1m
    price.pinned = pinned
    if pinned:
        price.source_type = SOURCE_MANUAL_OVERRIDE
    price.fetched_at = utcnow()
    session.add(price)
    session.commit()
    session.refresh(price)
    return price


# ---------------------------------------------------------------------------
# Model-name resolution (CSV model strings -> known models)
# ---------------------------------------------------------------------------

def normalize_name(name: str) -> str:
    cleaned = "".join(ch if ch.isalnum() or ch == "." else " " for ch in name.lower())
    return "-".join(cleaned.split())


def resolve_model(session: Session, raw_name: str) -> Optional[ModelPrice]:
    """Match a raw model string against known models: exact normalized model_id,
    then display name, then the user-confirmed alias table."""
    normalized = normalize_name(raw_name)
    if not normalized:
        return None
    for price in list_prices(session):
        if normalize_name(price.model_id) == normalized:
            return price
    for price in list_prices(session):
        if normalize_name(price.display_name) == normalized:
            return price
    alias = session.exec(select(ModelAlias).where(ModelAlias.alias == normalized)).first()
    if alias:
        return get_price(session, alias.provider, alias.model_id)
    return None


def save_alias(session: Session, raw_name: str, provider: str, model_id: str) -> ModelAlias:
    normalized = normalize_name(raw_name)
    existing = session.exec(select(ModelAlias).where(ModelAlias.alias == normalized)).first()
    if existing:
        existing.provider = provider
        existing.model_id = model_id
        session.add(existing)
        session.commit()
        return existing
    alias = ModelAlias(alias=normalized, provider=provider, model_id=model_id)
    session.add(alias)
    session.commit()
    return alias
