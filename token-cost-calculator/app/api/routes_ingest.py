"""CSV import endpoints: preview (column mapping), import (costing), export."""
import csv
import io
import json
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, Form, HTTPException, UploadFile
from fastapi.responses import PlainTextResponse
from sqlmodel import Session

from ..calculation.engine import Aggregate, TokenUsage, compute_cost
from ..config import settings
from ..db import get_session
from ..ingestion.csv_parser import parse_csv, suggest_mapping
from ..pricing import store
from . import schemas
from .routes_calc import breakdown_out, price_card

router = APIRouter(prefix="/api/csv", tags=["csv"])

MAX_UPLOAD_BYTES = 20 * 1024 * 1024  # 20 MB


async def _read_upload(file: UploadFile) -> str:
    raw = await file.read()
    if len(raw) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="CSV larger than 20 MB")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        try:
            return raw.decode("latin-1")
        except UnicodeDecodeError:
            raise HTTPException(status_code=422, detail="file is not decodable text/CSV")


def _day_key(timestamp: Optional[str]) -> Optional[str]:
    """Best-effort date bucket from a CSV timestamp string."""
    if not timestamp:
        return None
    text = timestamp.strip()
    for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d", "%m/%d/%Y", "%d/%m/%Y"):
        try:
            return datetime.strptime(text[: len(fmt) + 6].split(".")[0][:19], fmt).date().isoformat()
        except ValueError:
            continue
    # ISO-ish fallback: leading YYYY-MM-DD
    if len(text) >= 10 and text[4] == "-" and text[7] == "-":
        return text[:10]
    return text


@router.post("/preview", response_model=schemas.CsvPreviewResponse)
async def preview(file: UploadFile, session: Session = Depends(get_session)):
    """First step of import: detected headers + suggested column mapping.

    If ``unmapped_required`` is non-empty the client must show a mapping step
    and re-submit /import with an explicit mapping — we never silently guess.
    """
    text = await _read_upload(file)
    reader = csv.DictReader(io.StringIO(text))
    headers = list(reader.fieldnames or [])
    if not headers:
        raise HTTPException(status_code=422, detail="empty file or no header row")
    mapping = suggest_mapping(headers)
    samples = []
    for i, row in enumerate(reader):
        if i >= 5:
            break
        samples.append(row)
    return schemas.CsvPreviewResponse(
        headers=headers,
        suggested_mapping=mapping,
        unmapped_required=[f for f in ("model", "input_tokens", "output_tokens") if not mapping.get(f)],
        sample_rows=samples,
    )


@router.post("/import", response_model=schemas.CsvImportResponse)
async def import_csv(
    file: UploadFile,
    mapping: Optional[str] = Form(default=None, description="JSON: canonical field -> CSV header"),
    model_map: Optional[str] = Form(
        default=None, description='JSON: raw model name -> {"provider": ..., "model_id": ...}'
    ),
    save_aliases: bool = Form(default=False),
    session: Session = Depends(get_session),
):
    text = await _read_upload(file)
    mapping_dict = None
    if mapping:
        try:
            mapping_dict = json.loads(mapping)
        except json.JSONDecodeError:
            raise HTTPException(status_code=422, detail="mapping is not valid JSON")
    manual_models: dict[str, dict] = {}
    if model_map:
        try:
            manual_models = {
                store.normalize_name(k): v for k, v in json.loads(model_map).items()
            }
        except (json.JSONDecodeError, AttributeError):
            raise HTTPException(status_code=422, detail="model_map is not valid JSON")

    result = parse_csv(text, mapping=mapping_dict)
    if result.unmapped_required:
        raise HTTPException(
            status_code=422,
            detail={
                "message": "required columns could not be mapped — supply a mapping",
                "unmapped_required": result.unmapped_required,
                "suggested_mapping": result.mapping,
                "headers": result.headers,
            },
        )

    items: list[schemas.LineItemOut] = []
    by_model: dict[str, Aggregate] = {}
    by_day: dict[str, Aggregate] = {}
    unrecognized: dict[str, schemas.UnrecognizedModelOut] = {}
    grand_total = 0.0

    for row in result.rows:
        price = store.resolve_model(session, row.model)
        if price is None:
            manual = manual_models.get(store.normalize_name(row.model))
            if manual:
                price = store.get_price(session, manual.get("provider", ""), manual.get("model_id", ""))
                if price is not None and save_aliases:
                    store.save_alias(session, row.model, price.provider, price.model_id)
        if price is None:
            # Never silently drop from totals: surface for manual mapping instead.
            entry = unrecognized.setdefault(
                row.model,
                schemas.UnrecognizedModelOut(raw_name=row.model, rows=0, total_tokens=0),
            )
            entry.rows += 1
            entry.total_tokens += (
                row.input_tokens + row.output_tokens
                + row.cache_read_tokens + row.cache_write_tokens
            )
            continue

        usage = TokenUsage(
            input_tokens=row.input_tokens,
            output_tokens=row.output_tokens,
            cache_read_tokens=row.cache_read_tokens,
            cache_write_tokens=row.cache_write_tokens,
        )
        breakdown = compute_cost(usage, price_card(price))
        items.append(
            schemas.LineItemOut(
                label=row.request_id or f"line {row.line_number}",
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
        model_key = f"{price.provider}/{price.model_id}"
        by_model.setdefault(model_key, Aggregate()).add(usage, breakdown)
        day = _day_key(row.timestamp)
        if day:
            by_day.setdefault(day, Aggregate()).add(usage, breakdown)
        grand_total = round(grand_total + breakdown.total, 8)

    return schemas.CsvImportResponse(
        currency=settings.currency,
        items=items,
        by_model=[schemas.AggregateOut(key=k, **a.__dict__) for k, a in sorted(by_model.items())],
        by_day=[schemas.AggregateOut(key=k, **a.__dict__) for k, a in sorted(by_day.items())],
        grand_total=grand_total,
        row_errors=[schemas.RowErrorOut(**e.__dict__) for e in result.errors],
        unrecognized_models=list(unrecognized.values()),
        rows_costed=len(items),
        rows_skipped=len(result.errors) + sum(u.rows for u in unrecognized.values()),
    )


@router.post("/export", response_class=PlainTextResponse)
def export_results(body: schemas.CalcResponse):
    """Export previously computed results (from /api/calc or /api/csv/import) as CSV."""
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(
        [
            "label", "provider", "model_id", "display_name",
            "input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens",
            "input_cost", "output_cost", "cache_read_cost", "cache_write_cost",
            f"total_cost_{body.currency.lower()}",
        ]
    )
    for item in body.items:
        writer.writerow(
            [
                item.label or "", item.provider, item.model_id, item.display_name,
                item.input_tokens, item.output_tokens,
                item.cache_read_tokens, item.cache_write_tokens,
                item.breakdown.input_cost, item.breakdown.output_cost,
                item.breakdown.cache_read_cost, item.breakdown.cache_write_cost,
                item.breakdown.total,
            ]
        )
    writer.writerow([])
    writer.writerow(["grand_total", body.grand_total, body.currency])
    return PlainTextResponse(buffer.getvalue(), media_type="text/csv")
