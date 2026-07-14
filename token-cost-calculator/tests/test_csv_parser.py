"""CSV ingestion tests: Cursor-format fixture, fuzzy headers, malformed rows."""
from app.ingestion.csv_parser import normalize_header, parse_csv, suggest_mapping


def read(fixtures_dir, name: str) -> str:
    return (fixtures_dir / name).read_text(encoding="utf-8")


def test_normalize_header():
    assert normalize_header("Input (w/ Cache Write)") == "input w cache write"
    assert normalize_header("  Output_Tokens ") == "output tokens"


def test_cursor_export_maps_correctly(fixtures_dir):
    """Cursor's 'Input (w/ Cache Write)' / '(w/o Cache Write)' / 'Cache Read' trio."""
    result = parse_csv(read(fixtures_dir, "cursor_usage.csv"))
    assert result.unmapped_required == []
    assert result.mapping["model"] == "Model"
    assert result.mapping["input_tokens"] == "Input (w/o Cache Write)"
    assert result.mapping["cache_write_tokens"] == "Input (w/ Cache Write)"
    assert result.mapping["cache_read_tokens"] == "Cache Read"
    assert result.mapping["output_tokens"] == "Output Tokens"
    assert result.mapping["cost"] == "Cost ($)"
    assert len(result.rows) == 4
    first = result.rows[0]
    assert first.model == "claude-sonnet-4-6"
    assert first.input_tokens == 3500
    assert first.cache_write_tokens == 12000
    assert first.cache_read_tokens == 88000
    assert first.output_tokens == 4200
    assert first.reported_cost == 0.18


def test_fuzzy_headers(fixtures_dir):
    """'LLM Engine' / 'Prompt Tokens' / 'Completion Tokens' still map."""
    result = parse_csv(read(fixtures_dir, "weird_headers.csv"))
    assert result.unmapped_required == []
    assert len(result.rows) == 2
    assert result.rows[0].input_tokens == 1_000_000


def test_malformed_rows_error_without_crashing(fixtures_dir):
    result = parse_csv(read(fixtures_dir, "malformed.csv"))
    assert len(result.rows) == 2  # good row + comma-formatted-number row
    assert result.rows[1].input_tokens == 3000  # "3,000" parsed
    assert len(result.errors) == 2
    reasons = " | ".join(e.reason for e in result.errors)
    assert "missing model" in reasons
    assert "bad token count" in reasons


def test_unmappable_columns_reported_not_guessed():
    result = parse_csv("colA,colB\n1,2\n")
    assert set(result.unmapped_required) == {"model", "input_tokens", "output_tokens"}
    assert result.rows == []


def test_explicit_mapping_overrides_detection():
    text = "m,a,b\nclaude-haiku-4-5,100,200\n"
    mapping = {"model": "m", "input_tokens": "a", "output_tokens": "b"}
    result = parse_csv(text, mapping=mapping)
    assert result.unmapped_required == []
    assert result.rows[0].input_tokens == 100
    assert result.rows[0].output_tokens == 200


def test_empty_file():
    result = parse_csv("")
    assert result.errors and result.errors[0].line_number == 0


def test_suggest_mapping_never_double_claims_a_header():
    mapping = suggest_mapping(["Model", "Input Tokens", "Output Tokens"])
    claimed = [v for v in mapping.values() if v]
    assert len(claimed) == len(set(claimed))
