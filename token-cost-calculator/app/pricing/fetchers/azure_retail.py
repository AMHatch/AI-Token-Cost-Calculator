"""Tier 1 (official API): Azure Retail Prices API.

Public, no-auth REST API returning structured JSON pricing for Azure services,
including Azure OpenAI token meters. https://prices.azure.com/api/retail/prices

Azure meters bill per 1K tokens with meter names like
"gpt-4o-0806-Inp-glbl" / "gpt-4o-0806-Outp-glbl" / "...-cached-Inp-glbl".
We take the Global deployment meters from one region to avoid duplicates and
convert to per-1M-token pricing.
"""
import logging
import re
from typing import Any

import httpx

from .base import Fetcher, FetcherError, PriceRecord

log = logging.getLogger(__name__)

API_URL = "https://prices.azure.com/api/retail/prices"
FILTER = (
    "serviceName eq 'Azure OpenAI' and priceType eq 'Consumption' "
    "and armRegionName eq 'eastus'"
)
MAX_PAGES = 30

_METER_RE = re.compile(
    r"^(?P<model>.+?)-(?P<kind>cached-Inp|Inp|Outp)(?:-glbl)?$", re.IGNORECASE
)


class AzureRetailFetcher(Fetcher):
    provider = "azure-openai"
    source_type = "official_api"
    source_ref = API_URL

    async def fetch(self, client: httpx.AsyncClient) -> list[PriceRecord]:
        items: list[dict] = []
        url: str | None = API_URL
        params: dict | None = {"$filter": FILTER, "currencyCode": "USD"}
        for _ in range(MAX_PAGES):
            if not url:
                break
            response = await client.get(url, params=params)
            response.raise_for_status()
            payload = response.json()
            items.extend(payload.get("Items", []))
            url = payload.get("NextPageLink")
            params = None  # next-page link already carries the query
        if not items:
            raise FetcherError("Azure Retail Prices API returned no items")
        return self.parse(items)

    def parse(self, raw: Any) -> list[PriceRecord]:
        """``raw`` is the list of Items from the Retail Prices API."""
        # model -> {"in": price_per_1m, "out": ..., "cached": ...}
        grouped: dict[str, dict[str, float]] = {}
        for item in raw:
            meter = item.get("meterName", "")
            unit = str(item.get("unitOfMeasure", ""))
            price = item.get("retailPrice")
            if price is None:
                continue
            match = _METER_RE.match(meter.strip())
            if not match:
                continue
            # Meters are per 1K tokens; normalize to per 1M.
            if "1K" in unit:
                per_1m = float(price) * 1000
            elif "1M" in unit:
                per_1m = float(price)
            else:
                continue
            model = match.group("model").lower()
            kind = match.group("kind").lower()
            bucket = grouped.setdefault(model, {})
            key = {"inp": "in", "outp": "out", "cached-inp": "cached"}[kind]
            # Keep the lowest price if duplicate meters appear (e.g. regional variants).
            bucket[key] = min(per_1m, bucket[key]) if key in bucket else per_1m

        records = []
        for model, tiers in sorted(grouped.items()):
            if "in" not in tiers or "out" not in tiers:
                continue  # need both directions to be usable
            records.append(
                PriceRecord(
                    provider=self.provider,
                    model_id=model,
                    display_name=model,
                    input_per_1m=round(tiers["in"], 6),
                    output_per_1m=round(tiers["out"], 6),
                    cached_input_per_1m=round(tiers["cached"], 6) if "cached" in tiers else None,
                    source_type=self.source_type,
                    source_ref=self.source_ref,
                )
            )
        if not records:
            raise FetcherError("no Azure OpenAI token meters could be parsed")
        return records
