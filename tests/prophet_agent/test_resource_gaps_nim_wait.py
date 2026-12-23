"""A caller's checkpoint no longer makes the rate-limit wait unbounded: checkpointed calls get a finite ceiling, while
the 30-minute default for calls without a checkpoint is unchanged. Offline: a fake clock and a provider that always
answers 429."""
from __future__ import annotations

import random

import httpx
import pytest

from prophet_agent.nim import Exhausted, NimClient
from prophet_agent.nim import transport

KEYS = ("nvapi-AAAA1111", "nvapi-BBBB2222", "nvapi-CCCC3333")
M1 = "nvidia/nemotron-3-ultra-550b-a55b"
MSGS = [{"role": "user", "content": "Say hi."}]


class FakeClock:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t

    def sleep(self, seconds: float) -> None:
        self.t += seconds


class NoShuffle(random.Random):
    def shuffle(self, x) -> None:
        return None


class Stop(Exception):
    pass


def test_a_checkpointed_call_stops_waiting_at_the_finite_ceiling(monkeypatch):
    monkeypatch.setattr(transport, "CHECKPOINT_WAIT_LIMIT_S", 300.0)
    clock = FakeClock()
    start = clock.t

    def refused(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, text="slow down", headers={"retry-after": "60"})

    def checkpoint() -> None:
        if clock.t - start > 5000.0:                 # a sanity stop: without a ceiling the wait would run on
            raise Stop()

    client = NimClient(list(KEYS), transport=httpx.MockTransport(refused), clock=clock, sleep=clock.sleep,
                       rng=NoShuffle())
    with pytest.raises(Exhausted):
        client.complete([M1], MSGS, budget_s=240.0, checkpoint=checkpoint)
    assert clock.t - start <= 300.0 + 240.0 + 5.0


def test_the_default_ceiling_for_uncheckpointed_calls_is_unchanged():
    assert transport.RATE_WAIT_LIMIT_S == 1800.0
    assert transport.CHECKPOINT_WAIT_LIMIT_S >= 3600.0 * 2   # large enough that a long goal run is not cut short
