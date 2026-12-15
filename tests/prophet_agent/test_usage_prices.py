"""Owner-entered prices (per million tokens) turn a run's tokens into an estimated cost, per currency. A model with no price
is listed as unpriced and adds nothing; a price that is not a finite amount in range or a known model is refused."""
import pytest

from prophet_agent.usage import PRICE_CURRENCIES, UsageLedger

KNOWN = {"nim-big", "fr-auto"}


def _ledger(tmp_path):
    return UsageLedger(tmp_path / "usage.sqlite")


def test_a_priced_run_costs_its_tokens_at_the_owners_prices(tmp_path):
    ledger = _ledger(tmp_path)
    ledger.record("nim", "nim-big", {"prompt_tokens": 2_000_000, "completion_tokens": 500_000}, mission_id="run-a")
    ledger.set_price("nim-big", "AUD", 3.0, 15.0, KNOWN)
    cost = ledger.cost_for_run("run-a")
    # 2 million input at 3 plus 0.5 million output at 15 is 6 + 7.5 = 13.5 AUD
    assert cost == {"estimate": True, "by_currency": {"AUD": 13.5}, "unpriced_models": []}


def test_a_model_with_no_price_is_listed_and_adds_nothing(tmp_path):
    ledger = _ledger(tmp_path)
    ledger.record("nim", "nim-big", {"prompt_tokens": 1_000_000, "completion_tokens": 0}, mission_id="run-b")
    ledger.record("fr", "fr-auto", {"prompt_tokens": 1_000_000, "completion_tokens": 1_000_000}, mission_id="run-b")
    ledger.set_price("nim-big", "USD", 1.0, 2.0, KNOWN)
    cost = ledger.cost_for_run("run-b")
    assert cost["by_currency"] == {"USD": 1.0}
    assert cost["unpriced_models"] == ["fr-auto"]


def test_a_run_with_no_calls_costs_nothing_and_lists_nothing(tmp_path):
    assert _ledger(tmp_path).cost_for_run("nothing") == {"estimate": True, "by_currency": {}, "unpriced_models": []}


def test_prices_are_summed_per_currency_not_mixed(tmp_path):
    ledger = _ledger(tmp_path)
    ledger.record("nim", "nim-big", {"prompt_tokens": 1_000_000, "completion_tokens": 0}, mission_id="run-c")
    ledger.record("fr", "fr-auto", {"prompt_tokens": 1_000_000, "completion_tokens": 0}, mission_id="run-c")
    ledger.set_price("nim-big", "AUD", 2.0, 2.0, KNOWN)
    ledger.set_price("fr-auto", "EUR", 4.0, 4.0, KNOWN)
    assert ledger.cost_for_run("run-c")["by_currency"] == {"AUD": 2.0, "EUR": 4.0}


def test_setting_a_price_again_replaces_it_and_clearing_removes_it(tmp_path):
    ledger = _ledger(tmp_path)
    ledger.set_price("nim-big", "AUD", 1.0, 1.0, KNOWN)
    ledger.set_price("nim-big", "USD", 5.0, 6.0, KNOWN)
    assert ledger.prices()["nim-big"]["currency"] == "USD"
    assert ledger.prices()["nim-big"]["input_per_million"] == 5.0
    ledger.clear_price("nim-big")
    assert ledger.prices() == {}


@pytest.mark.parametrize("model, currency, inp, out, reason", [
    ("unknown-model", "AUD", 1.0, 1.0, "unknown model"),
    ("nim-big", "XYZ", 1.0, 1.0, "currency must be one of"),
    ("nim-big", "AUD", -1.0, 1.0, "between 0 and"),
    ("nim-big", "AUD", 1.0, 1e9, "between 0 and"),
    ("nim-big", "AUD", float("nan"), 1.0, "must be a number"),
    ("nim-big", "AUD", float("inf"), 1.0, "must be a number"),
    ("nim-big", "AUD", True, 1.0, "must be a number"),
    ("nim-big", "AUD", "2.0", 1.0, "must be a number"),
])
def test_a_bad_price_is_refused_and_nothing_is_stored(tmp_path, model, currency, inp, out, reason):
    ledger = _ledger(tmp_path)
    with pytest.raises(ValueError, match=reason):
        ledger.set_price(model, currency, inp, out, KNOWN)
    assert ledger.prices() == {}


def test_every_currency_offered_is_accepted(tmp_path):
    ledger = _ledger(tmp_path)
    for code in PRICE_CURRENCIES:
        ledger.set_price("nim-big", code, 1.0, 1.0, KNOWN)
        assert ledger.prices()["nim-big"]["currency"] == code
