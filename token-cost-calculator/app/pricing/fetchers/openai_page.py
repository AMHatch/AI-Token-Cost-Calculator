"""OpenAI pricing — tier 2 (structured page data) with tier 3 (HTML) fallback.

OpenAI's first-party platform pricing has no public billing API, so we read the
public pricing docs page the same way as the Anthropic fetcher.
"""
import logging
from typing import Any

import httpx

from . import page_common
from .anthropic_page import AnthropicPageFetcher
from .base import FetcherError, PriceRecord

log = logging.getLogger(__name__)

PRICING_URL = "https://platform.openai.com/docs/pricing"


class OpenAIPageFetcher(AnthropicPageFetcher):
    """Same structured-first/table-fallback strategy; different provider + URL."""

    provider = "openai"
    source_type = "structured_page_data"
    source_ref = PRICING_URL

    async def fetch(self, client: httpx.AsyncClient) -> list[PriceRecord]:
        response = await client.get(PRICING_URL, follow_redirects=True)
        response.raise_for_status()
        return self.parse(response.text)

    def parse(self, raw: Any) -> list[PriceRecord]:
        html = str(raw)
        records = self._parse_structured(html)
        if not records:
            records = self._parse_tables(html)
        if not records:
            raise FetcherError(
                "OpenAI pricing page yielded no parseable prices (page structure changed?)"
            )
        return records
