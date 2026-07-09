"""Unit tests for the pure calculation engine."""
import pytest

from app.calculation.engine import (
    Aggregate,
    PriceCard,
    TokenUsage,
    compare,
    compute_cost,
)

OPUS = PriceCard(
    provider="anthropic", model_id="claude-opus-4-8",
    input_per_1m=5.0, output_per_1m=25.0,
    cached_input_per_1m=0.5, cache_write_per_1m=6.25,
)
HAIKU = PriceCard(
    provider="anthropic", model_id="claude-haiku-4-5",
    input_per_1m=1.0, output_per_1m=5.0,
)


def test_basic_cost():
    usage = TokenUsage(input_tokens=1_000_000, output_tokens=1_000_000)
    breakdown = compute_cost(usage, OPUS)
    assert breakdown.input_cost == 5.0
    assert breakdown.output_cost == 25.0
    assert breakdown.total == 30.0


def test_fractional_tokens():
    usage = TokenUsage(input_tokens=123_456, output_tokens=7_890)
    breakdown = compute_cost(usage, OPUS)
    assert breakdown.input_cost == pytest.approx(0.61728)
    assert breakdown.output_cost == pytest.approx(0.19725)
    assert breakdown.total == pytest.approx(0.81453)


def test_cache_tiers_use_discounted_rates():
    usage = TokenUsage(cache_read_tokens=1_000_000, cache_write_tokens=1_000_000)
    breakdown = compute_cost(usage, OPUS)
    assert breakdown.cache_read_cost == 0.5     # cached-input rate
    assert breakdown.cache_write_cost == 6.25   # cache-write rate
    assert breakdown.input_cost == 0.0


def test_cache_tokens_fall_back_to_input_rate_when_model_has_no_cache_tier():
    usage = TokenUsage(cache_read_tokens=1_000_000, cache_write_tokens=500_000)
    breakdown = compute_cost(usage, HAIKU)
    assert breakdown.cache_read_cost == 1.0   # input rate
    assert breakdown.cache_write_cost == 0.5  # input rate


def test_zero_usage_costs_nothing():
    breakdown = compute_cost(TokenUsage(), OPUS)
    assert breakdown.total == 0.0


def test_negative_tokens_rejected():
    with pytest.raises(ValueError):
        TokenUsage(input_tokens=-1)


def test_compare_sorts_cheapest_first():
    usage = TokenUsage(input_tokens=1_000_000, output_tokens=100_000)
    results = compare(usage, [OPUS, HAIKU])
    assert results[0].price.model_id == "claude-haiku-4-5"
    assert results[0].breakdown.total < results[1].breakdown.total


def test_aggregate_accumulates():
    agg = Aggregate()
    usage = TokenUsage(input_tokens=1_000_000, output_tokens=0)
    breakdown = compute_cost(usage, HAIKU)
    agg.add(usage, breakdown)
    agg.add(usage, breakdown)
    assert agg.rows == 2
    assert agg.input_tokens == 2_000_000
    assert agg.total_cost == pytest.approx(2.0)
