"""A panel forecast's run carries one chart-ready series per entity, so the results view can draw the interactive chart
for any of them (a picker), not only the static grid picture."""
from prophet_agent.tools.report_tool import panel_series


def _input(names):
    series = []
    for i, name in enumerate(names):
        hist = [10.0 + i + 0.5 * k for k in range(30)]
        point = [hist[-1] + 0.3 * (j + 1) for j in range(4)]
        series.append({"name": name, "history": hist, "point": point,
                       "q10": [p - 1 for p in point], "q90": [p + 1 for p in point], "centre_note": "centre: naive"})
    return {"title": "Panel", "note": "n", "series": series}


def test_each_series_carries_its_history_centre_and_band_for_the_chart():
    out = panel_series(_input(["Auckland", "Wellington"]))
    assert [s["name"] for s in out] == ["Auckland", "Wellington"]
    first = out[0]
    assert len(first["history"]) == 30 and len(first["point"]) == 4
    assert len(first["q10"]) == 4 and len(first["q90"]) == 4
    assert all(lo < p < hi for lo, p, hi in zip(first["q10"], first["point"], first["q90"]))


def test_a_run_without_series_gives_no_chart_series():
    assert panel_series({}) == []
    assert panel_series({"series": "not a list"}) == []


def test_the_series_are_capped_at_the_panel_limit():
    from prophet_agent.artifacts import MAX_PANEL
    out = panel_series(_input([f"s{i}" for i in range(MAX_PANEL + 5)]))
    assert len(out) == MAX_PANEL


def test_a_real_panel_pack_gives_its_drawn_series_to_the_api_as_it_reads_the_run():
    from prophet_agent.artifacts import build_panel_pack
    from prophet_agent.artifacts.report_content import _pack_input
    from prophet_agent.sandbox.runner import SANDBOX_ROOT

    series = [{"name": "Auckland", "history": [10.0 + 0.4 * k for k in range(40)], "point": [26.0, 26.5, 27.0],
               "q10": [24.0, 24.5, 25.0], "q90": [28.0, 28.5, 29.0]},
              {"name": "Wellington", "history": [20.0 - 0.1 * k for k in range(40)], "point": [15.0, 14.9, 14.8],
               "q10": [13.5, 13.4, 13.3], "q90": [16.5, 16.4, 16.3]}]
    res = build_panel_pack(series=series, title="Two regions", note="Test.")
    assert res.ok, res.stderr
    out = panel_series(_pack_input(res.run_id, SANDBOX_ROOT))
    assert [s["name"] for s in out] == ["Auckland", "Wellington"]
    assert out[0]["point"] == [26.0, 26.5, 27.0] and out[1]["q10"] == [13.5, 13.4, 13.3]
    assert len(out[0]["history"]) == 40
