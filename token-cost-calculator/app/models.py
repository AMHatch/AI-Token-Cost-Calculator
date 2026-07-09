"""Database tables."""
from datetime import datetime, timezone
from typing import Optional

from sqlmodel import Field, SQLModel, UniqueConstraint

# Source-type tiers, in preference order. Every stored price records which
# tier actually produced it so displayed costs are traceable.
SOURCE_OFFICIAL_API = "official_api"
SOURCE_STRUCTURED_PAGE = "structured_page_data"
SOURCE_HTML_SCRAPE = "html_scrape"
SOURCE_MANUAL_OVERRIDE = "manual_override"
SOURCE_SEED = "seed"


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class ModelPrice(SQLModel, table=True):
    __table_args__ = (UniqueConstraint("provider", "model_id"),)

    id: Optional[int] = Field(default=None, primary_key=True)
    provider: str = Field(index=True)
    model_id: str = Field(index=True)
    display_name: str
    input_per_1m: float
    output_per_1m: float
    cached_input_per_1m: Optional[float] = None
    cache_write_per_1m: Optional[float] = None
    context_window: Optional[int] = None
    source_type: str = SOURCE_SEED
    source_ref: str = ""  # URL or API endpoint the price came from
    fetched_at: datetime = Field(default_factory=utcnow)
    # A pinned (manually overridden) price is never clobbered by automated refresh.
    pinned: bool = False


class ModelAlias(SQLModel, table=True):
    """User-confirmed mapping from a raw CSV model string to a known model."""

    __table_args__ = (UniqueConstraint("alias",),)

    id: Optional[int] = Field(default=None, primary_key=True)
    alias: str = Field(index=True)  # stored normalized (see pricing.store.normalize_name)
    provider: str
    model_id: str
