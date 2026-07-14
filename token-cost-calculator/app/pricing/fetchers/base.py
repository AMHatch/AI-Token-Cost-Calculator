"""Fetcher contract.

Each provider gets a fetcher implementing the highest-priority pricing source
available for it:

    tier 1: official pricing/billing API        -> source_type "official_api"
    tier 2: structured data embedded in a page  -> source_type "structured_page_data"
    tier 3: HTML scraping (last resort)         -> source_type "html_scrape"

Every fetcher separates network I/O (``fetch``) from parsing (``parse``) so the
parser can be tested against recorded fixture responses without hitting live
endpoints.
"""
from abc import ABC, abstractmethod
from typing import Any, Optional

import httpx
from pydantic import BaseModel


class PriceRecord(BaseModel):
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


class FetcherError(Exception):
    """Raised when a fetcher cannot produce records (network or parse failure)."""


class Fetcher(ABC):
    provider: str
    source_type: str
    source_ref: str

    @abstractmethod
    async def fetch(self, client: httpx.AsyncClient) -> list[PriceRecord]:
        """Retrieve raw data over the network and delegate to ``parse``."""

    @abstractmethod
    def parse(self, raw: Any) -> list[PriceRecord]:
        """Turn a raw response body into normalized price records (pure, testable)."""
