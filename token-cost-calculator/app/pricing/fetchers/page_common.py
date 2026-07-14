"""Shared tier-2/tier-3 helpers for providers without a pricing/billing API.

Tier 2 — structured page data: look for JSON embedded in the page
(``<script type="application/json">``, ``__NEXT_DATA__`` hydration blobs, or
schema.org Offer markup) and mine it for price-shaped objects. Far more stable
than parsing rendered HTML.

Tier 3 — HTML scraping: defensive table scan for "$X / MTok"-style cells.

Both are best-effort by design: pages change without notice, so failures log
loudly and return nothing — the refresh job then keeps the last known-good
cached price rather than storing zeros.
"""
import json
import logging
import re
from typing import Any, Iterator, Optional

from bs4 import BeautifulSoup

log = logging.getLogger(__name__)

# e.g. "$3.00", "$0.80 / MTok", "3.00"
_MONEY_RE = re.compile(r"\$?\s*(\d+(?:\.\d+)?)")


def extract_embedded_json(html: str) -> Iterator[Any]:
    """Yield every parseable JSON blob embedded in the page (tier 2)."""
    soup = BeautifulSoup(html, "html.parser")
    for script in soup.find_all("script"):
        script_type = (script.get("type") or "").lower()
        script_id = script.get("id") or ""
        if script_type in ("application/json", "application/ld+json") or script_id == "__NEXT_DATA__":
            text = script.string or script.get_text()
            if not text:
                continue
            try:
                yield json.loads(text)
            except (json.JSONDecodeError, ValueError):
                continue


def walk_for_price_objects(node: Any) -> Iterator[dict]:
    """Recursively find dicts that look like {model/name, input price, output price}."""
    if isinstance(node, dict):
        keys = {k.lower() for k in node}
        has_name = bool(keys & {"model", "name", "model_id", "title"})
        has_input = any("input" in k for k in keys)
        has_output = any("output" in k for k in keys)
        if has_name and has_input and has_output:
            yield node
        for value in node.values():
            yield from walk_for_price_objects(value)
    elif isinstance(node, list):
        for item in node:
            yield from walk_for_price_objects(item)


def first_money(value: Any) -> Optional[float]:
    """Pull a numeric dollar amount out of a value like '$3 / MTok' or 3.0."""
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        match = _MONEY_RE.search(value)
        if match:
            return float(match.group(1))
    return None


def scan_pricing_tables(html: str) -> list[dict]:
    """Tier 3: scan HTML tables for rows shaped like  model | $in | $out.

    Returns dicts: {"name": str, "input": float, "output": float, "cached": float|None}
    Only trusts tables whose header row mentions both input and output.
    """
    soup = BeautifulSoup(html, "html.parser")
    found: list[dict] = []
    for table in soup.find_all("table"):
        header_cells = [th.get_text(" ", strip=True).lower() for th in table.find_all("th")]
        if not header_cells:
            continue
        header_text = " ".join(header_cells)
        if "input" not in header_text or "output" not in header_text:
            continue

        def column_index(needle: str, exclude: str = "") -> Optional[int]:
            for i, cell in enumerate(header_cells):
                if needle in cell and (not exclude or exclude not in cell):
                    return i
            return None

        input_index = column_index("input", exclude="cach")
        output_index = column_index("output")
        cached_index = column_index("cach")
        if input_index is None or output_index is None:
            continue

        for row in table.find_all("tr"):
            cells = [td.get_text(" ", strip=True) for td in row.find_all("td")]
            if len(cells) <= max(input_index, output_index):
                continue
            name = cells[0]
            input_price = first_money(cells[input_index])
            output_price = first_money(cells[output_index])
            if not name or input_price is None or output_price is None:
                continue
            cached_price = (
                first_money(cells[cached_index])
                if cached_index is not None and cached_index < len(cells)
                else None
            )
            found.append(
                {"name": name, "input": input_price, "output": output_price, "cached": cached_price}
            )
    return found


def slugify(name: str) -> str:
    cleaned = "".join(ch if ch.isalnum() or ch in ".-" else " " for ch in name.lower())
    return "-".join(cleaned.split())
