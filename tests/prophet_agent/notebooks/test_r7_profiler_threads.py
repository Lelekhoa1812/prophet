"""A finished profiler thread is removed from the notebook's table (round 7, item 6)."""
from __future__ import annotations

from prophet_agent import notebooks as nb_module
from prophet_agent.datasets import DatasetStore
from prophet_agent.runtime.store import Store


def _notebooks(tmp_path):
    store = Store(tmp_path / "s.sqlite")
    datasets = DatasetStore(tmp_path / "datasets")
    return nb_module.Notebooks(store, datasets, tmp_path / "nb"), store


def test_a_profiler_thread_is_forgotten_once_it_finishes(tmp_path, monkeypatch):
    monkeypatch.setattr(nb_module.Notebooks, "profile_source", lambda self, sid: None)
    notebooks, store = _notebooks(tmp_path)
    nid = notebooks.create("t")["id"]
    notebooks.add_source(nid, "a.csv", b"a,b\n1,2\n")
    notebooks.wait_profiled(timeout=10)
    assert notebooks._profilers == {}


def test_a_profiler_that_fails_is_still_forgotten(tmp_path, monkeypatch):
    def boom(self, sid):
        raise RuntimeError("profiler crashed")

    monkeypatch.setattr(nb_module.Notebooks, "profile_source", boom)
    notebooks, _ = _notebooks(tmp_path)
    nid = notebooks.create("t")["id"]
    try:
        notebooks.add_source(nid, "a.csv", b"a,b\n1,2\n")
    except RuntimeError:
        pass
    notebooks.wait_profiled(timeout=10)
    assert notebooks._profilers == {}
