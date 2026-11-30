"""Mission 11: the versioned event calendar and its tool."""
import copy
import importlib
import json
import re
from datetime import date

import pytest

from prophet_agent import events

tool = importlib.import_module("prophet_agent.tools.event_calendar_tool")


def doc():
    return events.load()


def test_shipped_calendar_is_valid_and_every_event_has_a_source():
    d = doc()
    assert events.validate(d) == []
    assert all(e["sources"] and all(s["read_date"] and s["method"] for s in e["sources"]) for e in d["events"])


def test_rba_and_fomc_dates_are_those_fetched():
    ev = {e["event_id"]: e for e in doc()["events"]}
    rba26 = [e for e in ev.values() if e["area"] == "monetary_au" and e["start"].startswith("2026")]
    rba27 = [e for e in ev.values() if e["area"] == "monetary_au" and e["start"].startswith("2027")]
    assert len(rba26) == 8 and len(rba27) == 8
    assert ev["rba-2026-11-03-decision"]["outcome"]["values"]["cash_rate_target"] == 4.85
    fomc26 = sorted(e["start"] for e in ev.values() if e["area"] == "monetary_us" and e["start"].startswith("2026"))
    assert fomc26 == ["2026-01-28", "2026-03-18", "2026-04-29", "2026-06-17", "2026-07-29", "2026-09-16", "2026-10-28",
                      "2026-12-09"]
    assert ev["epl-2026-summer-window"]["end"] == "2026-09-01" and ev["epl-2027-winter-window"]["start"] == "2027-01-01"


def test_validation_rejects_the_defects():
    base = doc()
    cases = {
        "no source": lambda e: e.update(sources=[]),
        "occurred without observed_on": lambda e: e.update(status="occurred", outcome={"summary": "x"}),
        "official from snippet": lambda e: e.update(date_confidence="official",
                                                    sources=[{**e["sources"][0], "method": "snippet"}]),
        "bad kind": lambda e: e.update(kind="rumour"),
        "branch without probability": lambda e: e.update(scenario={"opens_branch": True, "branch_id": "b"}),
        "none with a value": lambda e: e.update(scenario={"opens_branch": True, "branch_id": "b",
                                                          "probability": {"source": "none", "value": 0.3}}),
        "postponed without origin": lambda e: e.update(status="postponed"),
        "time without tz": lambda e: e.update(time_local="09:00", tz=None),
        "bad target": lambda e: e.update(targets=["BTC"]),
    }
    for name, mutate in cases.items():
        d = copy.deepcopy(base)
        target = next(e for e in d["events"] if e["event_id"] == "abs-labour-force-2026-12-17")
        mutate(target)
        assert events.validate(d), name


def test_duplicate_ids_are_rejected():
    d = copy.deepcopy(doc())
    d["events"].append(copy.deepcopy(d["events"][0]))
    assert any("repeated" in p for p in events.validate(d))


def test_upcoming_is_sorted_windowed_and_target_specific():
    rows = events.upcoming("AURATE", date(2026, 11, 30), 12)
    starts = [e["start"] for e in rows]
    assert starts == sorted(starts) and starts[0] == "2026-12-08"
    assert all(e["start"] <= "2027-12-01" for e in rows) and "rba-2027-11-02-decision" in {e["event_id"] for e in rows}
    assert all("AURATE" in e["targets"] for e in rows)
    epl = events.upcoming("EPL", date(2027, 1, 15), 3)
    assert {e["event_id"] for e in epl} == {"epl-2026-27-season-start", "epl-2027-winter-window"}
    with pytest.raises(ValueError):
        events.upcoming("BTC", date(2026, 1, 1))


def test_each_of_the_six_targets_has_events_ahead():
    for t in events.TARGETS:
        assert events.upcoming(t, date(2026, 11, 30), 12), t


def test_recent_returns_only_occurred_latest_first():
    rows = events.recent("AURATE", date(2026, 11, 30), 6)
    assert rows and all(e["status"] == "occurred" for e in rows)
    assert [e["start"] for e in rows] == sorted((e["start"] for e in rows), reverse=True)


def test_target_of_maps_domains():
    assert events.target_of("policy_rate", "Australia") == "AURATE"
    assert events.target_of("labour_market", "Vietnam") == "VNUNEMP"
    assert events.target_of("equity_index", "United States") == "SPX"
    assert events.target_of("general", None) is None


def test_tool_reads_the_target_from_the_goal_and_labels_branches():
    out = tool._run({"goal": "Forecast Australia's RBA cash rate target for 5 years", "as_of": "2026-11-30"}, "k")
    assert out["target"] == "AURATE" and out["ahead"] and out["branches"]
    assert all(b["probability"]["source"] in events.PROB_SOURCES for b in out["branches"])
    seen = tool.observe(out)
    assert seen["ahead"][0].startswith("2026-12-08")


def test_tool_rejects_bad_arguments():
    for bad in ({}, {"target": "AURATE", "months": 0}, {"target": "AURATE", "as_of": "soon"}, {"target": "AURATE", "x": 1},
                {"goal": "bake a cake"}):
        with pytest.raises(Exception):
            tool._run(bad, "k")


def test_calendar_holds_no_licence_wording():
    text = events.PATH.read_text(encoding="utf-8")
    assert not re.search(r"licen[cs]e|research use|non-commercial|terms of use", text, re.I)
    json.loads(text)


def test_catalogue_families_are_known_to_their_domain_and_ids_are_unique():
    """Mission 11: every registered driver names a family its domain knows, once; at most the scan's cap per domain."""
    from prophet_agent.opendata import driver_series as ds
    from prophet_agent.research import driver_families as df
    import importlib
    MAX_DRIVERS = importlib.import_module("prophet_agent.tools.driver_scan_tool").MAX_DRIVERS
    for dom, place in [("labour_market", "Australia"), ("labour_market", "Vietnam"), ("policy_rate", "Australia"),
                       ("precious_metal", None), ("equity_index", None)]:
        keys = {f["key"] for f in df.DOMAINS[dom]["families"]}
        rows = ds.candidates(dom, place)
        assert 8 <= len(rows) <= MAX_DRIVERS, (dom, place, len(rows))
        assert len({c["id"] for c in rows}) == len(rows)
        assert {c["family"] for c in rows} <= keys, (dom, [c for c in rows if c["family"] not in keys])
        assert len({c["family"] for c in rows}) >= 6


def test_quarterly_fred_series_are_read_from_six_months_after_their_stamp():
    from prophet_agent.opendata import driver_series as ds
    for dom, place, sid in [("precious_metal", None, "GFDEGDQ188S"), ("policy_rate", "Australia", "QAUR628BIS")]:
        row = next(c for c in ds.candidates(dom, place) if c["id"] == sid)
        assert row["lag_days"] == ds.FRED_QUARTERLY_LAG_DAYS == 183


def test_oecd_monthly_series_carry_their_publication_lag():
    from prophet_agent.opendata import driver_series as ds
    rows = [c for dom, place in [("labour_market", "Australia"), ("policy_rate", "Australia")] for c in ds.candidates(dom, place)
            if "OECD" in c["label"]]
    assert rows and all(c["lag_days"] == ds.OECD_LAG_DAYS for c in rows)
    assert not any("lag_days" in c for c in ds.candidates("precious_metal", None) if "OECD" not in c["label"]
                   and c["id"] != "GFDEGDQ188S")
