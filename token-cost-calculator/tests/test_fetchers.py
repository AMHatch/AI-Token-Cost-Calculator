"""Pricing fetcher tests against recorded fixture responses (no live network)."""
import json

import pytest

from app.pricing.fetchers.anthropic_page import AnthropicPageFetcher
from app.pricing.fetchers.aws_pricelist import AwsBedrockFetcher
from app.pricing.fetchers.azure_retail import AzureRetailFetcher
from app.pricing.fetchers.base import FetcherError


def test_azure_retail_parse(fixtures_dir):
    payload = json.loads((fixtures_dir / "azure_retail.json").read_text())
    records = AzureRetailFetcher().parse(payload["Items"])
    by_id = {r.model_id: r for r in records}

    gpt4o = by_id["gpt-4o-0806"]
    assert gpt4o.input_per_1m == pytest.approx(2.5)     # 0.0025/1K -> 2.5/1M
    assert gpt4o.output_per_1m == pytest.approx(10.0)
    assert gpt4o.cached_input_per_1m == pytest.approx(1.25)
    assert gpt4o.source_type == "official_api"

    assert "gpt-4o-mini-0718" in by_id
    assert "orphan-model" not in by_id  # input-only meter: unusable, excluded
    assert "some-unrelated-meter" not in by_id


def test_aws_bedrock_parse(fixtures_dir):
    payload = json.loads((fixtures_dir / "aws_bedrock.json").read_text())
    records = AwsBedrockFetcher().parse(payload)
    by_id = {r.model_id: r for r in records}

    sonnet = by_id["claude-sonnet-4.6"]
    assert sonnet.input_per_1m == pytest.approx(3.0)    # 0.003/1K -> 3.0/1M
    assert sonnet.output_per_1m == pytest.approx(15.0)
    assert sonnet.cached_input_per_1m == pytest.approx(0.3)
    assert "Anthropic" in sonnet.display_name

    assert "nova-pro" in by_id
    assert "ghost-model" not in by_id  # product without an OnDemand price: excluded


def test_anthropic_page_html_table_fallback(fixtures_dir):
    html = (fixtures_dir / "anthropic_pricing.html").read_text()
    records = AnthropicPageFetcher().parse(html)
    by_id = {r.model_id: r for r in records}

    opus = by_id["claude-opus-4.8"]
    assert opus.input_per_1m == pytest.approx(5.0)
    assert opus.output_per_1m == pytest.approx(25.0)
    assert opus.cached_input_per_1m == pytest.approx(0.5)
    assert opus.source_type == "html_scrape"  # tier 3 was used and recorded as such
    assert len(records) == 3


def test_anthropic_page_structured_data_preferred(fixtures_dir):
    html = (fixtures_dir / "anthropic_pricing_structured.html").read_text()
    records = AnthropicPageFetcher().parse(html)
    by_id = {r.model_id: r for r in records}

    assert by_id["claude-opus-4.8"].input_per_1m == pytest.approx(5.0)
    assert by_id["claude-opus-4.8"].source_type == "structured_page_data"  # tier 2
    assert by_id["claude-haiku-4.5"].output_per_1m == pytest.approx(5.0)


def test_unparseable_page_raises_instead_of_returning_zeros():
    with pytest.raises(FetcherError):
        AnthropicPageFetcher().parse("<html><body><p>nothing here</p></body></html>")
