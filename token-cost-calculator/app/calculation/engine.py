"""Pure cost-calculation engine.

No web-framework or database imports — this module is deliberately dependency-free
so it can be unit-tested in isolation and reused from any front end.

Pricing semantics:
- ``input_tokens``  — regular (uncached) input tokens, billed at ``input_per_1m``.
- ``output_tokens`` — billed at ``output_per_1m``.
- ``cache_read_tokens``  — billed at ``cached_input_per_1m`` when the model has a
  cached-input tier, else at the regular input rate.
- ``cache_write_tokens`` — billed at ``cache_write_per_1m`` when the model has a
  cache-write tier, else at the regular input rate.
"""
from dataclasses import dataclass, field
from typing import Optional, Sequence

TOKENS_PER_UNIT = 1_000_000


@dataclass(frozen=True)
class PriceCard:
    provider: str
    model_id: str
    input_per_1m: float
    output_per_1m: float
    cached_input_per_1m: Optional[float] = None
    cache_write_per_1m: Optional[float] = None


@dataclass(frozen=True)
class TokenUsage:
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0

    def __post_init__(self) -> None:
        for name in ("input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens"):
            value = getattr(self, name)
            if value < 0:
                raise ValueError(f"{name} must be non-negative, got {value}")

    @property
    def total_tokens(self) -> int:
        return (
            self.input_tokens + self.output_tokens
            + self.cache_read_tokens + self.cache_write_tokens
        )


@dataclass(frozen=True)
class CostBreakdown:
    input_cost: float
    output_cost: float
    cache_read_cost: float
    cache_write_cost: float

    @property
    def total(self) -> float:
        return round(
            self.input_cost + self.output_cost + self.cache_read_cost + self.cache_write_cost, 8
        )


def compute_cost(usage: TokenUsage, price: PriceCard) -> CostBreakdown:
    """Cost = (tokens / 1M) * price_per_1M, per pricing tier."""
    cache_read_rate = (
        price.cached_input_per_1m
        if price.cached_input_per_1m is not None
        else price.input_per_1m
    )
    cache_write_rate = (
        price.cache_write_per_1m
        if price.cache_write_per_1m is not None
        else price.input_per_1m
    )
    return CostBreakdown(
        input_cost=round(usage.input_tokens / TOKENS_PER_UNIT * price.input_per_1m, 8),
        output_cost=round(usage.output_tokens / TOKENS_PER_UNIT * price.output_per_1m, 8),
        cache_read_cost=round(usage.cache_read_tokens / TOKENS_PER_UNIT * cache_read_rate, 8),
        cache_write_cost=round(usage.cache_write_tokens / TOKENS_PER_UNIT * cache_write_rate, 8),
    )


@dataclass(frozen=True)
class Comparison:
    price: PriceCard
    breakdown: CostBreakdown


def compare(usage: TokenUsage, prices: Sequence[PriceCard]) -> list[Comparison]:
    """Same token counts costed against several models, cheapest first."""
    results = [Comparison(price=p, breakdown=compute_cost(usage, p)) for p in prices]
    return sorted(results, key=lambda c: c.breakdown.total)


@dataclass
class Aggregate:
    """Running totals for a group of costed rows (e.g. per model, per day)."""

    rows: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    total_cost: float = 0.0

    def add(self, usage: TokenUsage, breakdown: CostBreakdown) -> None:
        self.rows += 1
        self.input_tokens += usage.input_tokens
        self.output_tokens += usage.output_tokens
        self.cache_read_tokens += usage.cache_read_tokens
        self.cache_write_tokens += usage.cache_write_tokens
        self.total_cost = round(self.total_cost + breakdown.total, 8)
