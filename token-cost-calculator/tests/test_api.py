"""End-to-end API tests over a seeded temp database (TestClient, no network)."""
import json


def test_models_seeded(client):
    models = client.get("/api/models").json()
    assert len(models) >= 10
    ids = {m["model_id"] for m in models}
    assert "claude-opus-4-8" in ids
    assert all(m["source_type"] == "seed" for m in models)  # provenance visible


def test_manual_calc(client):
    response = client.post(
        "/api/calc",
        json={
            "items": [
                {
                    "provider": "anthropic", "model_id": "claude-opus-4-8",
                    "input_tokens": 1_000_000, "output_tokens": 200_000,
                },
                {
                    "provider": "anthropic", "model_id": "claude-haiku-4-5",
                    "input_tokens": 500_000, "output_tokens": 0,
                },
            ]
        },
    )
    assert response.status_code == 200
    data = response.json()
    # opus: 5.0 + 0.2*25 = 10.0 ; haiku: 0.5
    assert data["grand_total"] == 10.5
    assert data["items"][0]["breakdown"]["total"] == 10.0
    assert len(data["by_model"]) == 2


def test_calc_unknown_model_422(client):
    response = client.post(
        "/api/calc",
        json={"items": [{"provider": "nope", "model_id": "ghost", "input_tokens": 1}]},
    )
    assert response.status_code == 422
    assert "unknown model" in response.json()["detail"]


def test_compare_cheapest_first(client):
    response = client.post(
        "/api/compare",
        json={
            "input_tokens": 1_000_000, "output_tokens": 100_000,
            "models": [
                {"provider": "anthropic", "model_id": "claude-opus-4-8"},
                {"provider": "anthropic", "model_id": "claude-haiku-4-5"},
            ],
        },
    )
    assert response.status_code == 200
    results = response.json()["results"]
    assert results[0]["model_id"] == "claude-haiku-4-5"
    totals = [r["breakdown"]["total"] for r in results]
    assert totals == sorted(totals)


def test_csv_preview_and_import(client, fixtures_dir):
    csv_bytes = (fixtures_dir / "cursor_usage.csv").read_bytes()

    preview = client.post(
        "/api/csv/preview", files={"file": ("usage.csv", csv_bytes, "text/csv")}
    ).json()
    assert preview["unmapped_required"] == []
    assert preview["suggested_mapping"]["model"] == "Model"
    assert len(preview["sample_rows"]) == 4

    response = client.post(
        "/api/csv/import", files={"file": ("usage.csv", csv_bytes, "text/csv")}
    )
    assert response.status_code == 200
    data = response.json()
    assert data["rows_costed"] == 3  # sonnet x2 + gpt-4o
    # mystery-model-x surfaced, not silently dropped
    assert data["unrecognized_models"][0]["raw_name"] == "mystery-model-x"
    assert data["unrecognized_models"][0]["rows"] == 1
    assert len(data["by_model"]) == 2
    assert len(data["by_day"]) == 2  # 2026-07-01 and 2026-07-02
    assert data["grand_total"] > 0


def test_csv_import_with_model_map_and_alias(client, fixtures_dir):
    csv_bytes = (fixtures_dir / "cursor_usage.csv").read_bytes()
    model_map = {"mystery-model-x": {"provider": "openai", "model_id": "gpt-4o-mini"}}

    response = client.post(
        "/api/csv/import",
        files={"file": ("usage.csv", csv_bytes, "text/csv")},
        data={"model_map": json.dumps(model_map), "save_aliases": "true"},
    )
    data = response.json()
    assert data["rows_costed"] == 4
    assert data["unrecognized_models"] == []

    # Alias persisted: a re-import resolves without the map.
    response2 = client.post(
        "/api/csv/import", files={"file": ("usage.csv", csv_bytes, "text/csv")}
    )
    assert response2.json()["unrecognized_models"] == []


def test_csv_import_unmappable_columns_422(client):
    response = client.post(
        "/api/csv/import", files={"file": ("x.csv", b"colA,colB\n1,2\n", "text/csv")}
    )
    assert response.status_code == 422
    detail = response.json()["detail"]
    assert "model" in detail["unmapped_required"]


def test_override_pins_price(client):
    models = client.get("/api/models").json()
    target = next(m for m in models if m["model_id"] == "gpt-4o")

    response = client.put(
        f"/api/pricing/{target['id']}/override",
        json={"input_per_1m": 9.99, "pinned": True},
    )
    assert response.status_code == 200
    updated = response.json()
    assert updated["input_per_1m"] == 9.99
    assert updated["pinned"] is True
    assert updated["source_type"] == "manual_override"


def test_export_roundtrip(client):
    calc = client.post(
        "/api/calc",
        json={"items": [{"provider": "anthropic", "model_id": "claude-haiku-4-5",
                         "input_tokens": 1_000_000, "output_tokens": 0}]},
    ).json()
    response = client.post("/api/csv/export", json=calc)
    assert response.status_code == 200
    text = response.text
    assert "claude-haiku-4-5" in text
    assert "grand_total" in text


def test_web_index_renders(client):
    response = client.get("/")
    assert response.status_code == 200
    assert "AI Token Usage" in response.text
