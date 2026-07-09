"""Tier 1 (official API): AWS Price List Bulk API for Amazon Bedrock.

Public, no-auth JSON offer files: https://pricing.us-east-1.amazonaws.com
We use the regional us-east-1 offer file for AmazonBedrock and extract
on-demand input/output token pricing per model.
"""
import logging
from typing import Any

import httpx

from .base import Fetcher, FetcherError, PriceRecord

log = logging.getLogger(__name__)

OFFER_URL = (
    "https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/"
    "AmazonBedrock/current/us-east-1/index.json"
)


class AwsBedrockFetcher(Fetcher):
    provider = "aws-bedrock"
    source_type = "official_api"
    source_ref = OFFER_URL

    async def fetch(self, client: httpx.AsyncClient) -> list[PriceRecord]:
        response = await client.get(OFFER_URL)
        response.raise_for_status()
        return self.parse(response.json())

    def parse(self, raw: Any) -> list[PriceRecord]:
        """``raw`` is the offer-file JSON (``products`` + ``terms.OnDemand``)."""
        products = raw.get("products", {})
        on_demand = raw.get("terms", {}).get("OnDemand", {})

        # sku -> USD price per unit
        sku_price: dict[str, float] = {}
        for sku, terms in on_demand.items():
            for term in terms.values():
                for dim in term.get("priceDimensions", {}).values():
                    usd = dim.get("pricePerUnit", {}).get("USD")
                    if usd is not None:
                        try:
                            sku_price[sku] = float(usd)
                        except ValueError:
                            continue

        grouped: dict[str, dict[str, Any]] = {}
        for sku, product in products.items():
            attrs = product.get("attributes", {})
            model = attrs.get("model") or attrs.get("titanModel")
            inference = str(attrs.get("inferenceType", "")).lower()
            if not model or sku not in sku_price:
                continue
            unit_price = sku_price[sku]
            # Bedrock token dimensions bill per 1K tokens.
            per_1m = unit_price * 1000
            bucket = grouped.setdefault(model, {"provider_name": attrs.get("provider", "")})
            if "input" in inference and "cache" not in inference:
                bucket["in"] = min(per_1m, bucket.get("in", per_1m))
            elif "output" in inference:
                bucket["out"] = min(per_1m, bucket.get("out", per_1m))
            elif "cache read" in inference or "cached" in inference:
                bucket["cached"] = min(per_1m, bucket.get("cached", per_1m))
            elif "cache write" in inference:
                bucket["cache_write"] = min(per_1m, bucket.get("cache_write", per_1m))

        records = []
        for model, tiers in sorted(grouped.items()):
            if "in" not in tiers or "out" not in tiers:
                continue
            model_id = model.lower().replace(" ", "-")
            records.append(
                PriceRecord(
                    provider=self.provider,
                    model_id=model_id,
                    display_name=f"{tiers.get('provider_name', '')} {model}".strip(),
                    input_per_1m=round(tiers["in"], 6),
                    output_per_1m=round(tiers["out"], 6),
                    cached_input_per_1m=round(tiers["cached"], 6) if "cached" in tiers else None,
                    cache_write_per_1m=(
                        round(tiers["cache_write"], 6) if "cache_write" in tiers else None
                    ),
                    source_type=self.source_type,
                    source_ref=self.source_ref,
                )
            )
        if not records:
            raise FetcherError("no Bedrock on-demand token prices could be parsed")
        return records
