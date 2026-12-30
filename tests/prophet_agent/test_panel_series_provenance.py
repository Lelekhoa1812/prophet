"""A panel run's chart series carry the source the pack recorded, so the results view does not caption every panel series
"source not recorded" when the run did record one. Where the pack recorded no source, the series says so rather than being
given one."""
from prophet_agent.tools.report_tool import panel_series


def _series(name):
    hist = [10.0 + 0.5 * k for k in range(30)]
    point = [hist[-1] + 0.3 * (j + 1) for j in range(4)]
    return {"name": name, "history": hist, "point": point,
            "q10": [p - 1 for p in point], "q90": [p + 1 for p in point]}


def test_every_series_carries_the_source_the_pack_recorded():
    out = panel_series({"history_label": "ABS, Cat 6401.0", "series": [_series("Auckland"), _series("Wellington")]})
    assert [s["provenance_label"] for s in out] == ["ABS, Cat 6401.0", "ABS, Cat 6401.0"]


def test_a_pack_with_no_recorded_source_gives_no_source_rather_than_inventing_one():
    out = panel_series({"series": [_series("Auckland")]})
    assert out[0]["provenance_label"] is None


def test_a_blank_recorded_source_counts_as_none():
    out = panel_series({"history_label": "   ", "series": [_series("Auckland")]})
    assert out[0]["provenance_label"] is None


def test_a_series_carries_the_band_the_run_recorded_for_it():
    band = {"band_source": "combination", "band_coverage": 0.86, "band_windows": 28}
    out = panel_series({"series": [_series("Auckland") | {"band_config": band}, _series("Wellington")]})
    assert out[0]["config"] == band
    assert out[1]["config"] is None


def test_a_series_with_no_recorded_band_is_not_given_one():
    out = panel_series({"series": [_series("Auckland")]})
    assert out[0]["config"] is None


def test_the_band_survives_a_real_panel_pack_build_and_read_back():
    from prophet_agent.artifacts import build_panel_pack
    from prophet_agent.artifacts.report_content import _pack_input
    from prophet_agent.sandbox.runner import SANDBOX_ROOT

    band = {"band_source": "calibrated", "band_coverage": 0.79}
    series = [dict(_series("Auckland"), band_config=band), dict(_series("Wellington"))]
    res = build_panel_pack(series=series, title="Two regions", note="Test.")
    assert res.ok, res.stderr
    out = panel_series(_pack_input(res.run_id, SANDBOX_ROOT))
    assert out[0]["config"] == band
    assert out[1]["config"] is None


def test_a_band_with_unknown_or_invented_keys_is_kept_only_as_recorded():
    from prophet_agent.artifacts import build_panel_pack
    from prophet_agent.artifacts.report_content import _pack_input
    from prophet_agent.sandbox.runner import SANDBOX_ROOT

    odd = {"band_source": "calibrated", "band_coverage": 0.79, "secret": "x", "band_windows": None}
    res = build_panel_pack(series=[dict(_series("Auckland"), band_config=odd)], title="One", note="Test.")
    assert res.ok, res.stderr
    out = panel_series(_pack_input(res.run_id, SANDBOX_ROOT))
    assert out[0]["config"] == {"band_source": "calibrated", "band_coverage": 0.79}


def test_a_plain_timesfm_panel_series_records_a_raw_band():
    """Live, 30 December 2026: a three-region pack drawn with TimesFM's own quantiles showed "band source not recorded",
    though the forecast records what the band is."""
    from prophet_agent.tools.report_tool import panel_band
    fc = {"config": {"band": {"basis": "TimesFM quantiles", "calibrated": False, "nominal": 0.8}}}
    assert panel_band(fc) == {"band_source": "raw"}


def test_a_forecast_that_records_no_band_is_still_not_given_one():
    from prophet_agent.tools.report_tool import panel_band
    assert panel_band({"config": {"backend": "mlx"}}) is None
    assert panel_band({}) is None


def test_a_pooled_model_band_is_not_called_a_recentred_timesfm_band():
    from prophet_agent.tools.report_tool import panel_band
    config = {"band": {"basis": "TimesFM quantiles"}}
    assert panel_band({"config": config, "centre": {"rule": "global_gbm"}}) == {"band_source": "pooled"}
    assert panel_band({"config": config, "centre": {"rule": "global_blend"}}) == {"band_source": "pooled_blend"}
