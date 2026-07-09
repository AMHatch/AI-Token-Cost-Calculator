"""Pydantic v2 request/response schemas for the JSON API."""
from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field


class PriceOut(BaseModel):
    id: int
    provider: str
    model_id: str
    display_name: str
    input_per_1m: float
    output_per_1m: float
    cached_input_per_1m: Optional[float] = None
    cache_write_per_1m: Optional[float] = None
    context_window: Optional[int] = None
    source_type: str
    source_ref: str
    fetched_at: datetime
    pinned: bool
    currency: str


class OverrideIn(BaseModel):
    input_per_1m: Optional[float] = Field(default=None, ge=0)
    output_per_1m: Optional[float] = Field(default=None, ge=0)
    cached_input_per_1m: Optional[float] = Field(default=None, ge=0)
    cache_write_per_1m: Optional[float] = Field(default=None, ge=0)
    pinned: bool = True


class LineItemIn(BaseModel):
    provider: str
    model_id: str
    input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    cache_read_tokens: int = Field(default=0, ge=0)
    cache_write_tokens: int = Field(default=0, ge=0)
    label: Optional[str] = None


class CalcRequest(BaseModel):
    items: list[LineItemIn] = Field(min_length=1)


class BreakdownOut(BaseModel):
    input_cost: float
    output_cost: float
    cache_read_cost: float
    cache_write_cost: float
    total: float


class LineItemOut(BaseModel):
    label: Optional[str] = None
    provider: str
    model_id: str
    display_name: str
    input_tokens: int
    output_tokens: int
    cache_read_tokens: int
    cache_write_tokens: int
    breakdown: BreakdownOut
    price_source_type: str
    price_fetched_at: datetime


class AggregateOut(BaseModel):
    key: str  # model id, day, etc.
    rows: int
    input_tokens: int
    output_tokens: int
    cache_read_tokens: int
    cache_write_tokens: int
    total_cost: float


class CalcResponse(BaseModel):
    currency: str
    items: list[LineItemOut]
    by_model: list[AggregateOut]
    grand_total: float


class CompareRequest(BaseModel):
    input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    cache_read_tokens: int = Field(default=0, ge=0)
    cache_write_tokens: int = Field(default=0, ge=0)
    models: list[dict] = Field(min_length=1, description='[{"provider": ..., "model_id": ...}]')


class CompareEntry(BaseModel):
    provider: str
    model_id: str
    display_name: str
    breakdown: BreakdownOut


class CompareResponse(BaseModel):
    currency: str
    results: list[CompareEntry]  # cheapest first


class CsvPreviewResponse(BaseModel):
    headers: list[str]
    suggested_mapping: dict[str, Optional[str]]
    unmapped_required: list[str]
    sample_rows: list[dict]


class RowErrorOut(BaseModel):
    line_number: int
    reason: str


class UnrecognizedModelOut(BaseModel):
    raw_name: str
    rows: int
    total_tokens: int


class CsvImportResponse(BaseModel):
    currency: str
    items: list[LineItemOut]
    by_model: list[AggregateOut]
    by_day: list[AggregateOut]
    grand_total: float
    row_errors: list[RowErrorOut]
    unrecognized_models: list[UnrecognizedModelOut]
    rows_costed: int
    rows_skipped: int


class RefreshOutcomeOut(BaseModel):
    provider: str
    source_type: str
    ok: bool
    records: int
    error: str = ""


class RefreshResponse(BaseModel):
    total_updated: int
    outcomes: list[RefreshOutcomeOut]


class AliasIn(BaseModel):
    raw_name: str
    provider: str
    model_id: str
