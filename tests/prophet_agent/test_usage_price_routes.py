"""The price routes: the owner sets or clears a model's price, a bad price is refused with a reason, and a run's usage
returns the estimated cost. Runs against a temporary data folder, so the real usage ledger is not touched."""
from fastapi.testclient import TestClient

from prophet_agent.api.app import create_app
from prophet_agent.api.service import MissionService
from prophet_agent.nim.providers import CATALOG
from prophet_agent.tools import default_tools
from prophet_agent.usage import ledger_for


def _client(tmp_path):
    service = MissionService(tmp_path / "api.sqlite", lambda: None, default_tools())
    service.settings.data_root = tmp_path          # the usage ledger lives in the data folder: keep it temporary
    return TestClient(create_app(service), base_url="http://127.0.0.1:8000"), service


def test_prices_start_empty_and_list_the_currencies_offered(tmp_path):
    client, _ = _client(tmp_path)
    body = client.get("/api/usage/prices").json()
    assert body["prices"] == {}
    assert "AUD" in body["currencies"] and "USD" in body["currencies"]


def test_a_price_is_set_for_a_catalog_model_and_a_run_then_costs_it(tmp_path):
    client, service = _client(tmp_path)
    model = CATALOG[0].id
    put = client.put("/api/usage/prices", json={"model": model, "currency": "AUD",
                                                "input_per_million": 2.0, "output_per_million": 8.0})
    assert put.status_code == 200
    assert put.json()["prices"][model]["currency"] == "AUD"

    mid = service.store.create_mission("Forecast demand", {})
    ledger_for(tmp_path).record("nim", model, {"prompt_tokens": 1_000_000, "completion_tokens": 250_000}, mission_id=mid)
    usage = client.get(f"/api/missions/{mid}/usage").json()
    assert usage["calls"] == 1
    # 1 million input at 2 plus a quarter million output at 8 is 2 + 2 = 4 AUD
    assert usage["cost"]["by_currency"] == {"AUD": 4.0}
    assert usage["cost"]["unpriced_models"] == []


def test_a_run_with_an_unpriced_model_names_it(tmp_path):
    client, service = _client(tmp_path)
    model = CATALOG[0].id
    mid = service.store.create_mission("Forecast demand", {})
    ledger_for(tmp_path).record("nim", model, {"prompt_tokens": 10, "completion_tokens": 10}, mission_id=mid)
    usage = client.get(f"/api/missions/{mid}/usage").json()
    assert usage["cost"] == {"estimate": True, "by_currency": {}, "unpriced_models": [model]}


def test_both_prices_null_clears_the_price(tmp_path):
    client, _ = _client(tmp_path)
    model = CATALOG[0].id
    client.put("/api/usage/prices", json={"model": model, "currency": "USD", "input_per_million": 1, "output_per_million": 1})
    cleared = client.put("/api/usage/prices", json={"model": model, "input_per_million": None, "output_per_million": None})
    assert cleared.status_code == 200
    assert cleared.json()["prices"] == {}


def test_a_bad_price_is_refused_with_the_reason(tmp_path):
    client, _ = _client(tmp_path)
    model = CATALOG[0].id
    unknown = client.put("/api/usage/prices", json={"model": "no-such-model", "currency": "AUD",
                                                    "input_per_million": 1, "output_per_million": 1})
    assert unknown.status_code == 422 and "unknown model" in unknown.json()["detail"]
    currency = client.put("/api/usage/prices", json={"model": model, "currency": "ZZZ",
                                                     "input_per_million": 1, "output_per_million": 1})
    assert currency.status_code == 422 and "currency" in currency.json()["detail"]
    half = client.put("/api/usage/prices", json={"model": model, "currency": "AUD",
                                                 "input_per_million": 1, "output_per_million": None})
    assert half.status_code == 422 and "must be a number" in half.json()["detail"]
    assert client.get("/api/usage/prices").json()["prices"] == {}
    assert client.put("/api/usage/prices", json={"input_per_million": 1, "output_per_million": 1}).status_code == 422
