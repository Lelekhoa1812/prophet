"""Advisory citation span check (roadmap item 8, Phase 2): a span a scenario cites must be in a result the tools printed."""
from prophet_agent.runtime import prediction_quality as pq

SPAN = "aaaaaaaaaaaa:120-480"
TABLE = "bbbbbbbbbbbb:table[2]:0-9"


def _fetch(span):
    return {"kind": "tool", "tool": "web_fetch", "args": {"url": "https://rba.example.org/x"},
            "result": {"ok": True, "passages": [{"text": "cash rate 3.60", "span": span}]}}


def _sf(evidence, shift=-5):
    row = {"name": "Cut", "probability": 0.3, "probability_source": "judgement", "shift_pct": shift, "evidence": evidence}
    return {"kind": "tool", "tool": "scenario_forecast", "args": {"scenarios": [row]}, "result": {"ok": True}}


def test_a_span_the_tools_printed_passes():
    out = pq.check_citation_spans([_fetch(SPAN), _sf(f"the cash rate is 3.60, see {SPAN}")])
    assert out["ok"] is True and out["severity"] == "warn"


def test_a_span_no_call_printed_is_flagged_with_its_value():
    out = pq.check_citation_spans([_fetch(SPAN), _sf("see cccccccccccc:1-2 for the figure")])
    assert out["ok"] is False and "cccccccccccc:1-2" in out["detail"] and out["severity"] == "warn"


def test_a_table_span_is_read_and_checked_like_a_passage_span():
    assert pq.check_citation_spans([_fetch(TABLE), _sf(f"the rate table {TABLE}")])["ok"] is True
    assert pq.check_citation_spans([_sf(f"the rate table {TABLE}")])["ok"] is False


def test_evidence_without_a_span_is_not_read():
    assert pq.check_citation_spans([_sf("the source says the rate was held, step 4")]) is None


def test_no_scenario_forecast_means_no_check():
    assert pq.check_citation_spans([_fetch(SPAN)]) is None


def test_the_check_is_in_the_standing_list():
    assert any(c["name"] == "citation_span_exists" for c in pq.prediction_checks([_fetch(SPAN), _sf(f"x {SPAN}")]))


def test_a_span_that_is_only_a_prefix_of_a_printed_span_is_not_printed():
    # "…:120-48" must not match the printed "…:120-480": the boundary after the span counts.
    out = pq.check_citation_spans([_fetch(SPAN), _sf("see aaaaaaaaaaaa:120-48 for it")])
    assert out["ok"] is False and "aaaaaaaaaaaa:120-48" in out["detail"]


def test_a_data_span_printed_by_a_landing_call_passes():
    landed = {"kind": "tool", "tool": "download_web_data", "args": {"url": "https://x.example.org/r.csv"},
              "result": {"ok": True, "span": "aaaaaaaaaaaa:data:0-9"}}
    out = pq.check_citation_spans([landed, _sf("the rate, see aaaaaaaaaaaa:data:0-9")])
    assert out["ok"] is True


def test_a_data_span_no_call_printed_is_flagged():
    out = pq.check_citation_spans([_sf("the rate, see aaaaaaaaaaaa:data:0-9")])
    assert out["ok"] is False and "aaaaaaaaaaaa:data:0-9" in out["detail"]


def test_a_row_span_the_landing_call_printed_passes_and_an_unprinted_one_is_flagged():
    landed = {"kind": "tool", "tool": "download_web_data", "args": {"url": "https://x.example.org/r.csv"},
              "result": {"ok": True, "row_spans": ["aaaaaaaaaaaa:row[0]", "aaaaaaaaaaaa:row[1]"]}}
    assert pq.check_citation_spans([landed, _sf("the first rate, aaaaaaaaaaaa:row[1]")])["ok"] is True
    assert pq.check_citation_spans([landed, _sf("a later rate, aaaaaaaaaaaa:row[7]")])["ok"] is False


def _landed():
    return {"kind": "tool", "tool": "opendata_fetch", "args": {"dataset": "rates"}, "result": {
        "ok": True, "row_spans": ["aaaaaaaaaaaa:row[0]", "aaaaaaaaaaaa:row[1]"],
        "first_rows": [["2026-11-01", "4.10"], ["2026-12-01", "4.35"]],
        "last_row_span": "aaaaaaaaaaaa:row[8]", "last_row": ["2027-07-01", "3,850.5"]}}


def test_a_cited_row_that_holds_the_stated_figure_passes():
    out = pq.check_row_values([_landed(), _sf("the rate was 4.35 in December, aaaaaaaaaaaa:row[1]")])
    assert out["ok"] is True and out["severity"] == "warn"


def test_a_cited_row_that_does_not_hold_the_stated_figure_is_flagged():
    out = pq.check_row_values([_landed(), _sf("the rate was 4.60 in December, aaaaaaaaaaaa:row[1]")])
    assert out["ok"] is False and "aaaaaaaaaaaa:row[1]" in out["detail"] and out["severity"] == "warn"


def test_the_last_row_is_checked_too_and_thousands_separators_are_read():
    assert pq.check_row_values([_landed(), _sf("the close was 3,850.5, aaaaaaaaaaaa:row[8]")])["ok"] is True
    assert pq.check_row_values([_landed(), _sf("the close was 9,999, aaaaaaaaaaaa:row[8]")])["ok"] is False


def test_a_row_the_tools_did_not_print_is_left_to_the_span_check():
    assert pq.check_row_values([_landed(), _sf("the rate was 4.35, aaaaaaaaaaaa:row[7]")]) is None


def test_a_row_citation_with_no_figure_in_its_evidence_is_not_read():
    assert pq.check_row_values([_landed(), _sf("see the December row, aaaaaaaaaaaa:row[1]")]) is None


def _stored_landing(tmp_path, data=b"date,rate\n2026-11-01,4.10\n2026-12-01,4.35\n2027-01-01,4.20\n"):
    """A landed CSV in a real dataset store, with the landing result that names it (its hash and its dataset id)."""
    import hashlib
    from prophet_agent.datasets import DatasetStore
    store = DatasetStore(tmp_path / "datasets")
    sha = hashlib.sha256(data).hexdigest()
    meta = store.add("rates.csv", data, provenance={"format": "csv", "sha256": sha})
    landed = {"kind": "tool", "tool": "opendata_fetch", "args": {"dataset": "rates"}, "result": {
        "ok": True, "dataset_id": meta["id"], "span": f"{sha[:12]}:data:0-3", "row_spans": [], "first_rows": []}}
    return store, landed, sha[:12]


def _with_root(root):
    return pq.LANDED_ROOT.set(root)


def test_an_unprinted_row_is_checked_against_the_landed_file(tmp_path):
    store, landed, sha12 = _stored_landing(tmp_path)
    token = _with_root(store.root)
    try:
        assert pq.check_row_values([landed, _sf(f"the rate was 4.35 in December, {sha12}:row[1]")])["ok"] is True
        out = pq.check_row_values([landed, _sf(f"the rate was 4.60 in December, {sha12}:row[1]")])
        assert out["ok"] is False and f"{sha12}:row[1]" in out["detail"] and out["severity"] == "warn"
    finally:
        pq.LANDED_ROOT.reset(token)


def test_without_a_store_an_unprinted_row_is_left_to_the_span_check(tmp_path):
    _, landed, sha12 = _stored_landing(tmp_path)
    assert pq.check_row_values([landed, _sf(f"the rate was 4.60, {sha12}:row[1]")]) is None


def test_a_landed_file_that_no_longer_matches_its_hash_is_not_read(tmp_path):
    store, landed, sha12 = _stored_landing(tmp_path)
    (store.path(landed["result"]["dataset_id"])).write_bytes(b"date,rate\n2026-12-01,9.99\n")
    token = _with_root(store.root)
    try:
        assert pq.check_row_values([landed, _sf(f"the rate was 9.99, {sha12}:row[1]")]) is None
    finally:
        pq.LANDED_ROOT.reset(token)


def test_a_row_past_the_end_of_the_file_is_left_to_the_span_check(tmp_path):
    store, landed, sha12 = _stored_landing(tmp_path)
    token = _with_root(store.root)
    try:
        assert pq.check_row_values([landed, _sf(f"the rate was 4.35, {sha12}:row[7]")]) is None
    finally:
        pq.LANDED_ROOT.reset(token)
