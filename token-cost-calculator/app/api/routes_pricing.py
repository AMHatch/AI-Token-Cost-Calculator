"""Pricing endpoints: model list, manual refresh, overrides, alias mapping."""
from fastapi import APIRouter, Depends, HTTPException
from sqlmodel import Session

from ..config import settings
from ..db import get_session
from ..pricing import store
from ..pricing.refresh import refresh_all
from . import schemas

router = APIRouter(prefix="/api", tags=["pricing"])


def _price_out(price) -> schemas.PriceOut:
    return schemas.PriceOut(**price.model_dump(), currency=settings.currency)


@router.get("/models", response_model=list[schemas.PriceOut])
def list_models(session: Session = Depends(get_session)):
    return [_price_out(p) for p in store.list_prices(session)]


@router.post("/pricing/refresh", response_model=schemas.RefreshResponse)
async def manual_refresh():
    """On-demand pricing refresh (the scheduled job runs the same code daily)."""
    report = await refresh_all()
    return schemas.RefreshResponse(
        total_updated=report.total_updated,
        outcomes=[schemas.RefreshOutcomeOut(**o.__dict__) for o in report.outcomes],
    )


@router.put("/pricing/{price_id}/override", response_model=schemas.PriceOut)
def override_price(
    price_id: int, body: schemas.OverrideIn, session: Session = Depends(get_session)
):
    price = store.apply_override(
        session,
        price_id,
        input_per_1m=body.input_per_1m,
        output_per_1m=body.output_per_1m,
        cached_input_per_1m=body.cached_input_per_1m,
        cache_write_per_1m=body.cache_write_per_1m,
        pinned=body.pinned,
    )
    if price is None:
        raise HTTPException(status_code=404, detail=f"no price with id {price_id}")
    return _price_out(price)


@router.post("/pricing/alias", status_code=201)
def add_alias(body: schemas.AliasIn, session: Session = Depends(get_session)):
    """Persist a user-confirmed mapping from a raw CSV model name to a known model."""
    if store.get_price(session, body.provider, body.model_id) is None:
        raise HTTPException(
            status_code=404, detail=f"unknown model {body.provider}/{body.model_id}"
        )
    alias = store.save_alias(session, body.raw_name, body.provider, body.model_id)
    return {"alias": alias.alias, "provider": alias.provider, "model_id": alias.model_id}
