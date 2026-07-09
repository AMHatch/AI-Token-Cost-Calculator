"""Seed the pricing database from the bundled fallback dataset.

The seed is demo data: it lets the app work offline / before the first
successful fetch, and every seeded row is marked source_type="seed" so its
provenance is visible in the UI. Automated fetchers overwrite it on refresh.
"""
import json
import logging
from pathlib import Path

from sqlmodel import Session, select

from ..models import SOURCE_SEED, ModelAlias, ModelPrice
from .store import normalize_name

log = logging.getLogger(__name__)

SEED_PATH = Path(__file__).parent / "seed_data.json"


def seed_if_empty(session: Session) -> int:
    """Load the seed dataset if the pricing table is empty. Returns rows added."""
    if session.exec(select(ModelPrice)).first() is not None:
        return 0
    data = json.loads(SEED_PATH.read_text(encoding="utf-8"))
    added = 0
    for entry in data["models"]:
        session.add(ModelPrice(**entry, source_type=SOURCE_SEED, source_ref=str(SEED_PATH.name)))
        added += 1
    for alias in data.get("aliases", []):
        session.add(
            ModelAlias(
                alias=normalize_name(alias["alias"]),
                provider=alias["provider"],
                model_id=alias["model_id"],
            )
        )
    session.commit()
    log.info("seeded %d model prices from %s", added, SEED_PATH.name)
    return added
