"""Anthropic pricing — tier 2 (structured page data) with tier 3 (HTML) fallback.

Anthropic has no public billing/pricing API, so we read the public pricing
page: first any embedded JSON hydration data, then visible pricing tables.
"""
import logging
from typing import Any

import httpx

from . import page_common
from .base import Fetcher, FetcherError, PriceRecord

log = logging.getLogger(__name__)

PRICING_URL = "https://platform.claude.com/docs/en/pricing"


class AnthropicPageFetcher(Fetcher):
    provider = "anthropic"
    source_type = "structured_page_data"  # downgraded to html_scrape per-record if tier 3 used
    source_ref = PRICING_URL

    async def fetch(self, client: httpx.AsyncClient) -> list[PriceRecord]:
        response = await client.get(PRICING_URL, follow_redirects=True)
        response.raise_for_status()
        return self.parse(response.text)

    def parse(self, raw: Any) -> list[PriceRecord]:
        html = str(raw)
        records = self._parse_structured(html)
        if records:
            return records
        records = self._parse_tables(html)
        if records:
            return records
        raise FetcherError(
            "Anthropic pricing page yielded no parseable prices (page structure changed?)"
        )

    def _parse_structured(self, html: str) -> list[PriceRecord]:
        records: list[PriceRecord] = []
        seen: set[str] = set()
        for blob in page_common.extract_embedded_json(html):
            for obj in page_common.walk_for_price_objects(blob):
                lowered = {k.lower(): v for k, v in obj.items()}
                name = str(
                    lowered.get("model") or lowered.get("model_id")
                    or lowered.get("name") or lowered.get("title")
                )
                input_price = output_price = cached_price = None
                for key, value in lowered.items():
                    money = page_common.first_money(value)
                    if money is None:
                        continue
                    if "cach" in key:
                        cached_price = money
                    elif "input" in key:
                        input_price = money
                    elif "output" in key:
                        output_price = money
                if input_price is None or output_price is None:
                    continue
                model_id = page_common.slugify(name)
                if not model_id or model_id in seen:
                    continue
                seen.add(model_id)
                records.append(
                    PriceRecord(
                        provider=self.provider, model_id=model_id, display_name=name,
                        input_per_1m=input_price, output_per_1m=output_price,
                        cached_input_per_1m=cached_price,
                        source_type="structured_page_data", source_ref=self.source_ref,
                    )
                )
        return records

    def _parse_tables(self, html: str) -> list[PriceRecord]:
        records = []
        for row in page_common.scan_pricing_tables(html):
            model_id = page_common.slugify(row["name"])
            if not model_id:
                continue
            records.append(
                PriceRecord(
                    provider=self.provider, model_id=model_id, display_name=row["name"],
                    input_per_1m=row["input"], output_per_1m=row["output"],
                    cached_input_per_1m=row.get("cached"),
                    source_type="html_scrape", source_ref=self.source_ref,
                )
            )
        return records
