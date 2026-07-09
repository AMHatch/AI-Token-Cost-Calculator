"""Manual-entry cost calculation and model comparison endpoints."""
from fastapi import APIRouter, Depends, HTTPException
from sqlmodel import Session

from ..calculation.engine import Aggregate, PriceCard, TokenUsage, compare, compute_cost
from ..config import settings
from ..db import get_session
from ..pricing import store
from . import schemas

router = APIRouter(prefix="/api", tags=["calculation"])


def price_card(price) -> PriceCard:
    return PriceCard(
        provider=price.provider,
        model_id=price.model_id,
        input_per_1m=price.input_per_1m,
        output_per_1m=price.output_per_1m,
        cached_input_per_1m=price.cached_input_per_1m,
        cache_write_per_1m=price.cache_write_per_1m,
    )


def breakdown_out(breakdown) -> schemas.BreakdownOut:
    return schemas.BreakdownOut(
        input_cost=breakdown.input_cost,
        output_cost=breakdown.output_cost,
        cache_read_cost=breakdown.cache_read_cost,
        cache_write_cost=breakdown.cache_write_cost,
        total=breakdown.total,
    )


@router.post("/calc", response_model=schemas.CalcResponse)
def calculate(body: schemas.CalcRequest, session: Session = Depends(get_session)):
    items: list[schemas.LineItemOut] = []
    by_model: dict[str, Aggregate] = {}
    grand_total = 0.0
    for index, item in enumerate(body.items):
        price = store.get_price(session, item.provider, item.model_id)
        if price is None:
            raise HTTPException(
                status_code=422,
                detail=f"items[{index}]: unknown model {item.provider}/{item.model_id}",
            )
        usage = TokenUsage(
            input_tokens=item.input_tokens,
            output_tokens=item.output_tokens,
            cache_read_tokens=item.cache_read_tokens,
            cache_write_tokens=item.cache_write_tokens,
        )
        breakdown = compute_cost(usage, price_card(price))
        items.append(
            schemas.LineItemOut(
                label=item.label,
                provider=price.provider,
                model_id=price.model_id,
                display_name=price.display_name,
                input_tokens=usage.input_tokens,
                output_tokens=usage.output_tokens,
                cache_read_tokens=usage.cache_read_tokens,
                cache_write_tokens=usage.cache_write_tokens,
                breakdown=breakdown_out(breakdown),
                price_source_type=price.source_type,
                price_fetched_at=price.fetched_at,
            )
        )
        key = f"{price.provider}/{price.model_id}"
        by_model.setdefault(key, Aggregate()).add(usage, breakdown)
        grand_total = round(grand_total + breakdown.total, 8)

    return schemas.CalcResponse(
        currency=settings.currency,
        items=items,
        by_model=[
            schemas.AggregateOut(key=key, **agg.__dict__) for key, agg in sorted(by_model.items())
        ],
        grand_total=grand_total,
    )


@router.post("/compare", response_model=schemas.CompareResponse)
def compare_models(body: schemas.CompareRequest, session: Session = Depends(get_session)):
    """Same token counts costed side-by-side across several models, cheapest first."""
    cards = []
    display_names = {}
    for index, ref in enumerate(body.models):
        provider, model_id = ref.get("provider", ""), ref.get("model_id", "")
        price = store.get_price(session, provider, model_id)
        if price is None:
            raise HTTPException(
                status_code=422, detail=f"models[{index}]: unknown model {provider}/{model_id}"
            )
        cards.append(price_card(price))
        display_names[(price.provider, price.model_id)] = price.display_name
    usage = TokenUsage(
        input_tokens=body.input_tokens,
        output_tokens=body.output_tokens,
        cache_read_tokens=body.cache_read_tokens,
        cache_write_tokens=body.cache_write_tokens,
    )
    results = compare(usage, cards)
    return schemas.CompareResponse(
        currency=settings.currency,
        results=[
            schemas.CompareEntry(
                provider=c.price.provider,
                model_id=c.price.model_id,
                display_name=display_names[(c.price.provider, c.price.model_id)],
                breakdown=breakdown_out(c.breakdown),
            )
            for c in results
        ],
    )
