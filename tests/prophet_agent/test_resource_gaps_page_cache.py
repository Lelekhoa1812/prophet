"""Page cache retention: age and total-size limits (off by default because saved pages back claim checks; 0 disables), oldest removed first, run at
most once a day from the write path. Offline: files live in a temporary folder."""
from __future__ import annotations

import os
import time

from prophet_agent.research import fetch

DAY = 86400


def _page(root, name: str, size: int, age_days: float, now: float):
    d = root / "pages"
    d.mkdir(parents=True, exist_ok=True)
    f = d / f"{name}.json"
    f.write_text("x" * size, encoding="utf-8")
    os.utime(f, (now - age_days * DAY, now - age_days * DAY))
    return f


def test_pages_older_than_the_age_limit_are_removed(tmp_path):
    now = time.time()
    old = _page(tmp_path, "old", 10, 40, now)
    new = _page(tmp_path, "new", 10, 1, now)
    r = fetch.prune_page_cache(tmp_path, max_age_days=30, max_bytes=0, now=now)
    assert not old.exists() and new.exists()
    assert r["removed"] == 1


def test_total_size_over_the_cap_removes_the_oldest_first(tmp_path):
    now = time.time()
    a = _page(tmp_path, "a", 600, 3, now)
    b = _page(tmp_path, "b", 600, 2, now)
    c = _page(tmp_path, "c", 600, 1, now)
    fetch.prune_page_cache(tmp_path, max_age_days=0, max_bytes=1000, now=now)
    assert not a.exists() and not b.exists() and c.exists()


def test_zero_limits_disable_pruning(tmp_path):
    now = time.time()
    old = _page(tmp_path, "old", 5000, 400, now)
    r = fetch.prune_page_cache(tmp_path, max_age_days=0, max_bytes=0, now=now)
    assert old.exists() and r["removed"] == 0


def test_defaults_and_environment_overrides(monkeypatch):
    monkeypatch.delenv("PROPHET_PAGE_CACHE_MAX_AGE_DAYS", raising=False)
    monkeypatch.delenv("PROPHET_PAGE_CACHE_MAX_GB", raising=False)
    assert fetch.page_cache_limits() == (0.0, 0.0)
    monkeypatch.setenv("PROPHET_PAGE_CACHE_MAX_AGE_DAYS", "0")
    monkeypatch.setenv("PROPHET_PAGE_CACHE_MAX_GB", "0.5")
    assert fetch.page_cache_limits() == (0.0, 0.5 * 1024 ** 3)
    monkeypatch.setenv("PROPHET_PAGE_CACHE_MAX_GB", "not a number")
    assert fetch.page_cache_limits()[1] == 0.0


def test_pruning_from_the_write_path_runs_at_most_once_a_day(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(fetch, "prune_page_cache", lambda cache_dir=None, **kw: calls.append(1) or {})
    t0 = 1_000_000.0
    fetch.maybe_prune_page_cache(tmp_path, now=t0)
    fetch.maybe_prune_page_cache(tmp_path, now=t0 + 3600)
    fetch.maybe_prune_page_cache(tmp_path, now=t0 + DAY + 1)
    assert len(calls) == 2


def test_the_page_write_path_goes_through_the_daily_prune(tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr(fetch, "maybe_prune_page_cache", lambda cache_dir=None, now=None: seen.append(cache_dir))
    target = tmp_path / "pages" / "k.json"
    fetch.store_page(target, {"ok": True, "text": "t"})
    assert target.exists() and seen == [tmp_path]
