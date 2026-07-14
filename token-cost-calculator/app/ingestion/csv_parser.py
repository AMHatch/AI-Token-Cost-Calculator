"""CSV ingestion with fuzzy header detection.

Cursor's usage export format is not standardized/stable, so nothing here assumes
a fixed column layout. Headers are matched case-insensitively against known
synonyms, then fuzzily (difflib). If the required fields can't be confidently
mapped, the caller gets a suggested mapping plus the unmapped fields so the UI
can offer a manual column-mapping step instead of guessing wrong.
"""
import csv
import io
from dataclasses import dataclass, field
from difflib import get_close_matches
from typing import Optional

# Canonical fields -> known header synonyms (normalized form).
# The "input (w/ cache write)" / "input (w/o cache write)" / "cache read" trio
# matches Cursor's usage export naming.
SYNONYMS: dict[str, list[str]] = {
    "model": ["model", "model name", "model id", "model used", "llm", "engine"],
    "input_tokens": [
        "input tokens", "input", "prompt tokens", "tokens in", "input token count",
        "input w o cache write", "uncached input tokens",
    ],
    "output_tokens": [
        "output tokens", "output", "completion tokens", "tokens out", "output token count",
    ],
    "cache_read_tokens": [
        "cache read", "cache read tokens", "cached tokens", "cache read input tokens",
        "cached input tokens",
    ],
    "cache_write_tokens": [
        "cache write", "cache write tokens", "cache creation input tokens",
        "input w cache write",
    ],
    "timestamp": ["date", "timestamp", "time", "created at", "datetime"],
    "request_id": ["request id", "session id", "id", "trace id", "kind"],
    "cost": ["cost", "price", "total cost", "cost usd", "amount"],
}

REQUIRED_FIELDS = ["model", "input_tokens", "output_tokens"]
FUZZY_CUTOFF = 0.8


def normalize_header(header: str) -> str:
    cleaned = "".join(ch if ch.isalnum() else " " for ch in header.lower())
    return " ".join(cleaned.split())


def suggest_mapping(headers: list[str]) -> dict[str, Optional[str]]:
    """Map each canonical field to the most likely CSV header (or None).

    Round 1 gives every field its exact synonym match first so a precise header
    (e.g. Cursor's "Input (w/ Cache Write)") can't be stolen by a looser match
    from another field. Round 2 then tries word-subset containment ("LLM" inside
    "LLM Engine") and finally difflib fuzzy matching for whatever remains.
    """
    normalized = {normalize_header(h): h for h in headers}
    mapping: dict[str, Optional[str]] = {canonical: None for canonical in SYNONYMS}
    claimed: set[str] = set()

    # Round 1: exact synonym matches for all fields.
    for canonical, synonyms in SYNONYMS.items():
        for syn in synonyms:
            original = normalized.get(syn)
            if original and original not in claimed:
                mapping[canonical] = original
                claimed.add(original)
                break

    # Round 2: word-subset, then fuzzy, for still-unmapped fields.
    for canonical, synonyms in SYNONYMS.items():
        if mapping[canonical]:
            continue
        found: Optional[str] = None
        for syn in synonyms:
            syn_words = set(syn.split())
            for norm, original in normalized.items():
                if original not in claimed and syn_words <= set(norm.split()):
                    found = original
                    break
            if found:
                break
        if found is None:
            candidates = [n for n, orig in normalized.items() if orig not in claimed]
            for syn in synonyms:
                close = get_close_matches(syn, candidates, n=1, cutoff=FUZZY_CUTOFF)
                if close:
                    found = normalized[close[0]]
                    break
        mapping[canonical] = found
        if found:
            claimed.add(found)
    return mapping


@dataclass
class UsageRow:
    line_number: int
    model: str
    input_tokens: int
    output_tokens: int
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    timestamp: Optional[str] = None
    request_id: Optional[str] = None
    reported_cost: Optional[float] = None


@dataclass
class RowError:
    line_number: int
    reason: str


@dataclass
class ParseResult:
    headers: list[str] = field(default_factory=list)
    mapping: dict[str, Optional[str]] = field(default_factory=dict)
    unmapped_required: list[str] = field(default_factory=list)
    rows: list[UsageRow] = field(default_factory=list)
    errors: list[RowError] = field(default_factory=list)


def _parse_int(value: Optional[str]) -> int:
    if value is None:
        return 0
    text = value.replace(",", "").strip()
    if not text:
        return 0
    return int(float(text))


def _parse_cost(value: Optional[str]) -> Optional[float]:
    if value is None:
        return None
    text = value.replace(",", "").replace("$", "").strip()
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def parse_csv(text: str, mapping: Optional[dict[str, Optional[str]]] = None) -> ParseResult:
    """Parse CSV text into usage rows.

    ``mapping`` (canonical field -> CSV header) overrides auto-detection — this is
    how a user-confirmed column mapping from the UI is applied. Bad rows land in
    ``errors`` with their line number; they never crash the import or silently
    vanish from totals.
    """
    result = ParseResult()
    reader = csv.DictReader(io.StringIO(text))
    if reader.fieldnames is None:
        result.errors.append(RowError(line_number=0, reason="empty file or no header row"))
        result.unmapped_required = list(REQUIRED_FIELDS)
        return result

    result.headers = list(reader.fieldnames)
    result.mapping = mapping if mapping is not None else suggest_mapping(result.headers)
    result.unmapped_required = [f for f in REQUIRED_FIELDS if not result.mapping.get(f)]
    if result.unmapped_required:
        return result  # caller must supply a mapping; don't guess

    def cell(row: dict, canonical: str) -> Optional[str]:
        header = result.mapping.get(canonical)
        return row.get(header) if header else None

    for line_number, row in enumerate(reader, start=2):  # line 1 is the header
        model = (cell(row, "model") or "").strip()
        if not model:
            result.errors.append(RowError(line_number, "missing model name"))
            continue
        try:
            usage = UsageRow(
                line_number=line_number,
                model=model,
                input_tokens=_parse_int(cell(row, "input_tokens")),
                output_tokens=_parse_int(cell(row, "output_tokens")),
                cache_read_tokens=_parse_int(cell(row, "cache_read_tokens")),
                cache_write_tokens=_parse_int(cell(row, "cache_write_tokens")),
                timestamp=(cell(row, "timestamp") or "").strip() or None,
                request_id=(cell(row, "request_id") or "").strip() or None,
                reported_cost=_parse_cost(cell(row, "cost")),
            )
        except ValueError as exc:
            result.errors.append(RowError(line_number, f"bad token count: {exc}"))
            continue
        if usage.input_tokens < 0 or usage.output_tokens < 0:
            result.errors.append(RowError(line_number, "negative token count"))
            continue
        result.rows.append(usage)
    return result
