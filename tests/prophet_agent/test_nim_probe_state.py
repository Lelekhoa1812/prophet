"""The first model of the chain, up or down, from one tiny completion (round 20261202-152245: HTTP 503 on the largest model)."""
from __future__ import annotations

from prophet_agent.nim.probe import top_model_state
from prophet_agent.nim.transport import DEFAULT_CHAIN


class Fake:
    def __init__(self, row):
        self.row, self.asked = row, []

    def check_model(self, model, messages, *, max_tokens, budget_s):
        self.asked.append((model, max_tokens, budget_s))
        return self.row


def test_a_verified_answer_and_a_429_are_up():
    assert top_model_state(Fake({"status": "verified", "http_status": 200, "error": None})) == "up"
    assert top_model_state(Fake({"status": "failed", "http_status": 429, "error": "rate limit"})) == "up"


def test_a_server_error_or_no_answer_is_down_and_the_chains_first_model_is_asked():
    fake = Fake({"status": "failed", "http_status": 503, "error": "unavailable"})
    assert top_model_state(fake) == "down" and fake.asked[0][0] == DEFAULT_CHAIN[0]
    assert top_model_state(Fake({"status": "failed", "http_status": None, "error": "no answer in 60s"})) == "down"


def test_a_refused_key_is_unknown_so_a_setup_problem_never_holds_a_round_back():
    assert top_model_state(Fake({"status": "failed", "http_status": 401, "error": "refused"})) == "unknown"
    assert top_model_state(Fake({"status": "failed", "http_status": 404, "error": "no such model"})) == "unknown"
