"""Pricing refresh orchestration.

Runs every registered fetcher, upserts what succeeds, and never lets one
provider's failure block the others. On failure the last known-good cached
price stays in place (with its original fetched_at timestamp, so the UI can
show staleness) — we never store zeros or wipe data on a bad fetch.
"""
import logging
from dataclasses import dataclass, field

import httpx
from sqlmodel import Session

from ..config import settings
from ..db import get_engine
from .fetchers import ALL_FETCHERS
from .store import upsert_records

log = logging.getLogger(__name__)

HTTP_TIMEOUT = 30.0


@dataclass
class FetcherOutcome:
    provider: str
    source_type: str
    ok: bool
    records: int = 0
    error: str = ""


@dataclass
class RefreshReport:
    outcomes: list[FetcherOutcome] = field(default_factory=list)

    @property
    def total_updated(self) -> int:
        return sum(o.records for o in self.outcomes if o.ok)


async def refresh_all() -> RefreshReport:
    report = RefreshReport()
    if not settings.enable_fetchers:
        log.info("fetchers disabled (TOKENCALC_ENABLE_FETCHERS=0); skipping refresh")
        return report
    async with httpx.AsyncClient(
        timeout=HTTP_TIMEOUT, headers={"User-Agent": "token-cost-calculator/0.1"}
    ) as client:
        for fetcher in ALL_FETCHERS:
            try:
                records = await fetcher.fetch(client)
            except Exception as exc:  # network or parse failure — log loudly, keep cache
                log.warning("pricing refresh failed for %s: %s", fetcher.provider, exc)
                report.outcomes.append(
                    FetcherOutcome(
                        provider=fetcher.provider, source_type=fetcher.source_type,
                        ok=False, error=str(exc),
                    )
                )
                continue
            with Session(get_engine()) as session:
                count = upsert_records(session, records)
            report.outcomes.append(
                FetcherOutcome(
                    provider=fetcher.provider, source_type=fetcher.source_type,
                    ok=True, records=count,
                )
            )
    return report


def start_scheduler():
    """Start the in-process daily refresh job. Returns the scheduler (or None)."""
    if not settings.enable_scheduler:
        return None
    from apscheduler.schedulers.asyncio import AsyncIOScheduler

    scheduler = AsyncIOScheduler()
    scheduler.add_job(refresh_all, "interval", hours=settings.refresh_interval_hours)
    scheduler.start()
    log.info("pricing refresh scheduled every %dh", settings.refresh_interval_hours)
    return scheduler
