"""Name lookups that hang: the number of live lookup threads is capped, so a resolver that never answers cannot
grow threads without limit. Offline: the resolver is a fake that blocks until the test releases it."""
from __future__ import annotations

import threading

from prophet_agent.research import netguard


def test_hanging_name_lookups_cannot_grow_threads_past_the_cap():
    release = threading.Event()

    def hang(host: str, port: int) -> list[str]:
        release.wait(20)
        return ["93.184.216.34"]

    try:
        refused = 0
        for i in range(40):
            try:
                netguard._bounded_lookup(hang, f"host{i}.example", 443, 0.05)
            except netguard.LookupTimeout:
                refused += 1
        alive = sum(1 for t in threading.enumerate() if t.name == "dns-lookup" and t.is_alive())
        assert alive <= 32
        assert refused >= 8                         # the lookups past the cap are refused, not queued forever
    finally:
        release.set()


def test_a_lookup_that_answers_still_returns_addresses():
    assert netguard._bounded_lookup(lambda h, p: ["93.184.216.34"], "ok.example", 443, 2.0) == ["93.184.216.34"]
