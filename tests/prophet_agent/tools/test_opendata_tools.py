"""Open-data planner tools: listing, guarded downloads, the mission's files and the sandbox reading them in the same run.
The network is replaced (fetch.open_client returns an httpx.MockTransport, names resolve to a public address), and the
dataset store lives under tmp_path, so nothing is sent or resolved."""
import hashlib
import re
from pathlib import Path

import httpx
import pytest

from prophet_agent.api.service import MissionService
from prophet_agent.datasets import DatasetStore
from prophet_agent.opendata import fetch, sources
from prophet_agent.research import netguard
from prophet_agent.runtime.runner import ArgumentRejected
from prophet_agent.tools import default_tools
from prophet_agent.tools import opendata_tools as od
from prophet_agent.tools.opendata_tools import LiveMounts, OpenDataContext

FIXTURES = Path(__file__).resolve().parents[1] / "opendata" / "fixtures"
CSV_BYTES = (FIXTURES / "open_meteo_daily.csv").read_bytes()
PUBLIC = "93.184.216.34"
FORECAST = {"latitude": 52.52, "longitude": 13.41, "daily": "temperature_2m_max,precipitation_sum",
            "timezone": "Europe/Berlin", "forecast_days": 7}
ARCHIVE = {"latitude": 52.52, "longitude": 13.41, "start_date": "2024-01-01", "end_date": "2024-01-07"}
WEB_URL = "https://data.example.org/files/daily.csv"


@pytest.fixture
def served(monkeypatch):
    """Serve ``body`` with ``content_type`` for every request, and count the requests."""
    state = {"calls": 0, "body": CSV_BYTES, "content_type": "text/csv", "status": 200}

    def handler(request):
        state["calls"] += 1
        return httpx.Response(state["status"], headers={"content-type": state["content_type"]}, content=state["body"])

    monkeypatch.setattr(fetch, "open_client", lambda timeout_s: httpx.Client(transport=httpx.MockTransport(handler),
                                                                              follow_redirects=False))
    monkeypatch.setattr(netguard, "_default_resolver", lambda host, port: [PUBLIC])
    return state


class Mission:
    """The part of a mission the download tools see: its dataset store, and the ids recorded on it."""

    def __init__(self, root: Path):
        self.store = DatasetStore(root / "datasets")
        self.ids: list[str] = []

    def context(self) -> OpenDataContext:
        return OpenDataContext(store=self.store, attach=self.ids.append)


@pytest.fixture
def mission(tmp_path):
    return Mission(tmp_path)


# --- listing ----------------------------------------------------------------------------------------------------------

def test_open_data_sources_returns_the_three_source_keys():
    tool = default_tools()["open_data_sources"]
    out = tool.fn({}, "k")
    assert {source["key"] for source in out["sources"]} == set(sources.SOURCES)
    assert tool.idempotent is True


def test_downloads_are_offered_only_with_a_mission_context(mission):
    assert "download_open_data" not in default_tools()
    assert "download_web_data" not in default_tools()
    tools = default_tools(opendata=mission.context())
    assert {"download_open_data", "download_web_data", "open_data_sources"} <= set(tools)
    assert all(tools[name].doc and tools[name].title and tools[name].activity
               for name in ("download_open_data", "download_web_data", "open_data_sources"))


def test_planner_text_for_the_download_tools_says_nothing_about_licensing():
    for tool in default_tools(opendata=OpenDataContext(store=None, attach=None)).values():
        if tool.name in ("open_data_sources", "download_open_data", "download_web_data"):
            assert not re.search(r"licen[cs]e(?!_key)|terms of use|non-commercial|research use", tool.doc, re.IGNORECASE), tool.name


# --- source downloads -------------------------------------------------------------------------------------------------

def test_download_open_data_stores_the_preview_and_the_second_call_returns_the_stored_copy(served, mission):
    tool = default_tools(opendata=mission.context())["download_open_data"]
    first = tool.fn({"source": "open_meteo_forecast", "params": FORECAST}, "k1")
    assert served["calls"] == 1
    assert first["source"] == "open_meteo_forecast"
    assert first["row_count"] == 7
    assert first["columns"] == ["time", "temperature_2m_max", "precipitation_sum"]
    assert len(first["first_rows"]) == 5 and first["first_rows"][0] == ["2024-01-01", "4.5", "0.0"]
    assert first["sandbox_file"] == f"in/{first['name']}"
    assert mission.ids == [first["dataset_id"]]

    second = tool.fn({"source": "open_meteo_forecast", "params": FORECAST}, "k2")
    assert served["calls"] == 1, "the same source and parameters must not download a second time"
    assert second["dataset_id"] == first["dataset_id"]
    assert mission.ids == [first["dataset_id"]]


def test_invalid_source_key_and_parameters_are_clear_tool_errors_before_any_request(served, mission):
    tool = default_tools(opendata=mission.context())["download_open_data"]
    with pytest.raises(ValueError, match="unknown source key"):
        tool.fn({"source": "no_such_source", "params": {}}, "k")
    with pytest.raises(ValueError, match="latitude"):
        tool.fn({"source": "open_meteo_forecast", "params": {**FORECAST, "latitude": 200}}, "k")
    with pytest.raises(ValueError, match="missing required parameter"):
        tool.fn({"source": "open_meteo_archive", "params": {"latitude": 1, "longitude": 1}}, "k")
    with pytest.raises(ValueError, match="extra"):
        tool.fn({"source": "open_meteo_forecast", "params": FORECAST, "extra": 1}, "k")
    with pytest.raises(ArgumentRejected, match="params must be an object"):
        tool.fn({"source": "ecb_sdmx", "params": "flow=EXR"}, "k")
    assert served["calls"] == 0
    assert mission.ids == []


def test_a_parameter_written_beside_the_source_is_used_and_checked(served, mission):
    tool = default_tools(opendata=mission.context())["download_open_data"]
    first = tool.fn({"source": "open_meteo_forecast", "params": FORECAST}, "k1")
    beside = tool.fn({"source": "open_meteo_forecast", "name": "weather.csv", **FORECAST}, "k2")
    assert beside["dataset_id"] == first["dataset_id"] and served["calls"] == 1
    with pytest.raises(ValueError, match="latitude"):
        tool.fn({"source": "open_meteo_forecast", **FORECAST, "latitude": 200}, "k3")


def test_the_file_limit_refuses_a_download_once_the_mission_is_full(served, mission, monkeypatch):
    monkeypatch.setattr(od, "MAX_MISSION_FILES", 1)
    tool = default_tools(opendata=mission.context())["download_open_data"]
    tool.fn({"source": "open_meteo_forecast", "params": FORECAST}, "k1")
    with pytest.raises(ValueError, match="already holds 1 files"):
        tool.fn({"source": "open_meteo_archive", "params": ARCHIVE}, "k2")
    assert served["calls"] == 1 and len(mission.ids) == 1


def test_mounted_names_take_a_numeric_suffix_when_a_name_is_taken(tmp_path):
    first, second = tmp_path / "a.csv", tmp_path / "b.csv"
    live = LiveMounts({"a.csv": first})
    assert live.add("a.csv", second) == "a_2.csv"
    assert live.name_of(second) == "a_2.csv" and live.name_of(tmp_path / "x") is None
    assert len(live) == 2


# --- web downloads ----------------------------------------------------------------------------------------------------

def test_download_web_data_stores_a_csv_with_an_unverified_licence_key_and_provenance(served, mission):
    tool = default_tools(opendata=mission.context())["download_web_data"]
    out = tool.fn({"url": WEB_URL}, "k1")
    assert out["source"] == "web" and out["licence_key"] == "unverified"
    assert out["name"] == "daily.csv" and out["sandbox_file"] == "in/daily.csv"
    assert out["row_count"] == 7 and out["columns"][0] == "time"
    stored = mission.store.get(out["dataset_id"])
    provenance = stored["provenance"]
    assert provenance["url"] == WEB_URL and provenance["final_url"] == WEB_URL
    assert provenance["content_type"] == "text/csv" and provenance["format"] == "csv"
    assert provenance["sha256"] == hashlib.sha256(CSV_BYTES).hexdigest() and provenance["bytes"] == len(CSV_BYTES)
    assert provenance["retrieved_at"] and provenance["licence_key"] == "unverified"
    assert mission.store.path(out["dataset_id"]).read_bytes() == CSV_BYTES
    assert mission.ids == [out["dataset_id"]]
    assert out["series_bound"] is False


def test_a_caller_supplied_name_is_not_the_stored_file_name(served, mission):
    tool = default_tools(opendata=mission.context())["download_web_data"]
    out = tool.fn({"url": WEB_URL, "name": "other_series.csv"}, "k1")
    assert out["caller_name_ignored"] is True
    assert out["name"] == "daily.csv"
    assert out["series_bound"] is False
    assert "bind_series" in default_tools(opendata=mission.context())


def test_download_web_data_returns_the_stored_copy_for_the_same_url(served, mission):
    tool = default_tools(opendata=mission.context())["download_web_data"]
    first = tool.fn({"url": WEB_URL}, "k1")
    second = tool.fn({"url": WEB_URL}, "k2")
    assert served["calls"] == 1 and second["dataset_id"] == first["dataset_id"]


def test_a_stored_copy_past_the_reuse_window_is_fetched_again(served, mission, monkeypatch):
    """Panel EPL (2026-12-01): a fixtures file fetched on 2026-11-27 came back for a mission run four days later."""
    from prophet_agent.tools import opendata_tools
    tool = default_tools(opendata=mission.context())["download_web_data"]
    first = tool.fn({"url": WEB_URL}, "k1")
    monkeypatch.setattr(opendata_tools, "REUSE_S", -1.0)
    second = tool.fn({"url": WEB_URL}, "k2")
    assert served["calls"] == 2 and second["dataset_id"] != first["dataset_id"]


def test_a_known_licence_key_is_recorded_and_an_unknown_one_is_stored_unverified(served, mission):
    tool = default_tools(opendata=mission.context())["download_web_data"]
    out = tool.fn({"url": "https://data.example.org/a.csv", "licence_key": "ecb"}, "k1")
    assert out["licence_key"] == "ecb"
    other = tool.fn({"url": "https://data.example.org/b.csv", "licence_key": "made-up"}, "k2")
    assert other["licence_key"] == "unverified"
    with pytest.raises(ValueError, match="licence_key must be text"):
        tool.fn({"url": "https://data.example.org/c.csv", "licence_key": 3}, "k3")
    assert served["calls"] == 2


@pytest.mark.parametrize("content_type, body, message", [
    ("text/html", b"<html><body>a,b</body></html>", "no data table"),
    ("text/plain", b"<!doctype html><html>a,b</html>", "HTML"),
    ("text/plain", b"just words\nmore words\n", "numeric"),
    ("text/csv", b"a,b\n", "no data rows"),
    ("application/json", b'{"a": 1}', "holds almost no data"),
    ("application/octet-stream", b"\x00\x01\x02", "parses as CSV or JSON"),
])
def test_download_web_data_refuses_a_body_that_is_not_a_csv_or_json_table(served, mission, content_type, body, message):
    served["content_type"], served["body"] = content_type, body
    tool = default_tools(opendata=mission.context())["download_web_data"]
    with pytest.raises(ValueError, match=message):
        tool.fn({"url": WEB_URL}, "k")
    assert mission.ids == []
    assert list(mission.store.root.glob("*")) == [], "a refused body must not leave a dataset folder behind"


def test_download_web_data_refuses_a_private_address_without_a_request(served, mission):
    tool = default_tools(opendata=mission.context())["download_web_data"]
    with pytest.raises(ValueError, match="refused"):
        tool.fn({"url": "https://10.0.0.5/data.csv"}, "k")
    with pytest.raises(ValueError, match="must start with https"):
        tool.fn({"url": "http://data.example.org/data.csv"}, "k")
    assert served["calls"] == 0


# --- the mission's files reach the sandbox ----------------------------------------------------------------------------

def test_a_downloaded_file_is_read_by_sandbox_python_in_the_same_run(served, mission):
    tools = default_tools(opendata=mission.context())
    got = tools["download_open_data"].fn({"source": "open_meteo_forecast", "params": FORECAST}, "k1")
    code = (f"import os\nprint(sorted(os.listdir('in')))\n"
            f"print(open({got['sandbox_file']!r}).readline().strip())\n"
            f"print(len(open({got['sandbox_file']!r}).read().splitlines()))\n")
    out = tools["sandbox_python"].fn({"code": code}, "run-key-" + "0" * 22)
    assert out["ok"], out["stderr"]
    lines = out["stdout"].splitlines()
    assert got["name"] in lines[0]
    # The stored file is the table alone: the sandbox reads the time header first, then the seven data rows.
    assert lines[1] == "time,temperature_2m_max,precipitation_sum"
    assert lines[2] == "8"


def test_web_research_lands_a_data_table_for_the_sandbox(served, mission, monkeypatch):
    from prophet_agent.research.fetch import Page
    from prophet_agent.research.search import Hit, SearchResult
    from prophet_agent.tools import research_tools as rt
    body = b"# year month day decimal co2\n" + b"1974 5 19 1974.3781 333.46\n" * 40
    served["content_type"], served["body"] = "text/plain", body
    url = "https://gml.noaa.gov/webdata/ccgg/trends/co2/co2_daily_mlo.txt"
    monkeypatch.setattr(rt, "registry_pages", lambda family, about=None: [])
    monkeypatch.setattr(rt, "rank_report", lambda hits, **kw: (list(hits), 0))
    monkeypatch.setattr(rt, "web_search", lambda q, **kw: SearchResult(
        [Hit(title="NOAA", url=url, snippet="daily", rank=1, backend="bing")], backend="bing"))
    monkeypatch.setattr(rt, "fetch_page", lambda fetch_url, **kw: Page(
        url=fetch_url, final_url=fetch_url, text=body.decode(), ok=True))
    tools = default_tools(opendata=mission.context())
    out = tools["web_research"].fn({"queries": ["Mauna Loa daily CO2"], "fetch_top": 1}, "k")
    assert out["sources"][0]["passages"] == []
    assert out["sources"][0]["sandbox_file"] == "in/co2_daily_mlo.txt"
    assert out["sources"][0]["row_count"] == 40
    code = ("n = sum(1 for line in open('in/co2_daily_mlo.txt') if line.strip() and not line.startswith('#'))\n"
            "print(n)\n")
    ran = tools["sandbox_python"].fn({"code": code}, "run-key-" + "4" * 22)
    assert ran["ok"], ran.get("stderr")
    assert ran["stdout"].strip() == "40"


def test_web_fetch_of_a_cached_plain_table_mounts_the_full_file(served, mission, monkeypatch):
    # media "" is a page restored from the research cache. The fetch must still store every row.
    from prophet_agent.research.fetch import Page
    from prophet_agent.tools import research_tools as rt
    header = b"# year month day decimal co2\n"
    row = b"1974 5 19 1974.3781 333.46\n"
    body = header + row * 40
    served["content_type"], served["body"] = "text/plain", body
    monkeypatch.setattr(rt, "fetch_page", lambda url, **kw: Page(
        url=url, final_url=url, text=body.decode(), ok=True, note="text clipped to 60000 characters"))
    tools = default_tools(opendata=mission.context())
    out = tools["web_fetch"].fn({"url": "https://gml.noaa.gov/webdata/ccgg/trends/co2/co2_daily_mlo.txt",
                                 "queries": ["CO2"]}, "k")
    assert out["data_file"] is True and "passages" not in out
    assert out["sandbox_file"] == "in/co2_daily_mlo.txt" and out["row_count"] == 40
    assert out["last_row"][-1] == "333.46"
    assert "mounted at in/co2_daily_mlo.txt" in out["note"]
    code = (f"n = sum(1 for line in open({out['sandbox_file']!r}) if line.strip() and not line.startswith('#'))\n"
            "print(n)\n")
    ran = tools["sandbox_python"].fn({"code": code}, "run-key-" + "3" * 22)
    assert ran["ok"], ran.get("stderr")
    assert ran["stdout"].strip() == "40"


def test_a_plain_text_numeric_table_is_stored_whole_and_the_sandbox_reads_it(served, mission):
    # SciRes-20261124-114145: co2_daily_mlo.txt is text/plain, about 580,000 bytes, and the 60,000-character
    # research cap left the sandbox with a clipped passage. The download stores the bytes it fetched.
    header = b"# year month day decimal co2\n"
    row = b"1974 5 19 1974.3781 333.46\n"
    body = header + row * 3000
    assert len(body) > 60_000
    served["content_type"], served["body"] = "text/plain; charset=utf-8", body
    tools = default_tools(opendata=mission.context())
    out = tools["download_web_data"].fn({"url": "https://gml.noaa.gov/webdata/ccgg/trends/co2/co2_daily_mlo.txt"}, "k1")
    assert out["row_count"] == 3000
    assert out["columns"] == [f"column_{i}" for i in range(1, 6)]
    assert out["sandbox_file"] == "in/co2_daily_mlo.txt"
    stored = mission.store.get(out["dataset_id"])
    assert stored["provenance"]["format"] == "text"
    assert stored["provenance"]["bytes"] == len(body)
    assert mission.store.path(out["dataset_id"]).read_bytes() == body
    code = (f"text = open({out['sandbox_file']!r}, encoding='utf-8').read()\n"
            f"print(len(text.encode()))\n"
            f"print(sum(1 for line in text.splitlines() if line.strip() and not line.strip().startswith('#')))\n")
    ran = tools["sandbox_python"].fn({"code": code}, "run-key-" + "2" * 22)
    assert ran["ok"], ran.get("stderr")
    assert ran["stdout"].splitlines() == [str(len(body)), "3000"]


def test_a_notebook_turn_mounts_a_fetched_data_file(served, tmp_path, monkeypatch):
    # SciRes runs as a notebook turn. That path used to build tools without the dataset store, so the fetch
    # named the NOAA file and the sandbox never received it.
    from prophet_agent.research.fetch import Page
    from prophet_agent.tools import research_tools as rt
    service = MissionService(tmp_path / "nb.sqlite", lambda: None, default_tools(), tools_factory=default_tools)
    notebook = service.notebooks.create("CO2")
    mission_id = service.create_turn(notebook["id"], "forecast Mauna Loa daily CO2")
    body = b"# year month day decimal co2\n" + b"1974 5 19 1974.3781 333.46\n" * 40
    served["content_type"], served["body"] = "text/plain", body
    url = "https://gml.noaa.gov/webdata/ccgg/trends/co2/co2_daily_mlo.txt"
    monkeypatch.setattr(rt, "fetch_page", lambda fetch_url, **kw: Page(
        url=fetch_url, final_url=fetch_url, text=body.decode(), ok=True, media="text/plain"))
    tools = service.tools_for(service.store.mission(mission_id))
    assert "download_web_data" in tools
    out = tools["web_fetch"].fn({"url": url, "queries": ["CO2"]}, "k")
    assert out["sandbox_file"] == "in/co2_daily_mlo.txt" and out["row_count"] == 40
    ran = tools["sandbox_python"].fn(
        {"code": "print(sum(1 for line in open('in/co2_daily_mlo.txt') if line.strip() and not line.startswith('#')))\n"},
        "run-key-" + "5" * 22)
    assert ran["ok"], ran.get("stderr")
    assert ran["stdout"].strip() == "40"
    rebuilt = service.tools_for(service.store.mission(mission_id))
    again = rebuilt["sandbox_python"].fn({"code": "import os\nprint('co2_daily_mlo.txt' in os.listdir('in'))\n"},
                                         "run-key-" + "6" * 22)
    assert again["ok"] and again["stdout"].strip() == "True"


def test_the_mission_records_the_download_and_a_rebuilt_tool_set_mounts_it(served, tmp_path):
    service = MissionService(tmp_path / "m.sqlite", lambda: None, default_tools(), tools_factory=default_tools)
    mid = service.create("forecast the weather")
    tools = service.tools_for(service.store.mission(mid))
    got = tools["download_web_data"].fn({"url": WEB_URL}, "k1")
    assert service.store.mission(mid)["budget"]["dataset_ids"] == [got["dataset_id"]]

    rebuilt = service.tools_for(service.store.mission(mid))
    out = rebuilt["sandbox_python"].fn({"code": "import os\nprint(os.listdir('in'))"}, "run-key-" + "1" * 22)
    assert out["ok"] and got["name"] in out["stdout"]


def test_an_address_that_failed_for_good_is_not_fetched_again_in_the_mission(served, mission):
    """Panel NGSTORAGE (2026-11-26): the same refused EIA addresses were fetched twelve times."""
    from prophet_agent.tools.opendata_tools import LiveMounts, download_web_data_tool
    tool = download_web_data_tool(mission.context(), LiveMounts(None))
    served["status"] = 403
    with pytest.raises(fetch.DownloadError, match="HTTP 403"):
        tool.fn({"url": WEB_URL}, "k1")
    with pytest.raises(ValueError, match="already failed in this mission"):
        tool.fn({"url": WEB_URL}, "k2")
    assert served["calls"] == 1


def test_a_rate_limit_is_not_remembered_as_a_permanent_failure(served, mission):
    from prophet_agent.tools.opendata_tools import LiveMounts, download_web_data_tool
    tool = download_web_data_tool(mission.context(), LiveMounts(None))
    served["status"] = 429
    with pytest.raises(fetch.DownloadError, match="HTTP 429"):
        tool.fn({"url": WEB_URL}, "k1")
    served["status"] = 200
    assert tool.fn({"url": WEB_URL}, "k2")["row_count"] > 0


# --- VN Unemployment notebook (2026-11-27): codes are looked up, near misses resolve, failures say what to call next -----

def test_a_source_alias_and_parameter_aliases_resolve_and_the_result_says_so(served, mission):
    served["body"] = b"DATAFLOW,REF_AREA,FREQ,TIME_PERIOD,OBS_VALUE\nX,AUS,M,2024-01,4.1\nX,AUS,M,2024-02,4.0\n"
    tool = default_tools(opendata=mission.context())["download_open_data"]
    out = tool.fn({"source": "oecd", "params": {"flow": "OECD.SDD.TPS,DSD_LFS@DF_IALFS_UNE_M", "key": "AUS.M"}}, "k")
    assert out["source"] == "oecd_sdmx"
    assert any("'oecd' is 'oecd_sdmx'" in n for n in out["resolved"])
    assert any("'flow' is 'dataflow'" in n for n in out["resolved"])


def test_an_unknown_key_names_the_closest_and_points_at_the_catalogue_search():
    with pytest.raises(ValueError) as err:
        sources.get("ilostatt")
    assert "ilostat_sdmx" in str(err.value) and "search_open_data" in str(err.value)


def test_a_missing_fred_series_is_not_requested_twice_and_the_refusal_names_the_next_call(served, mission):
    served["status"], served["body"] = 404, b"not found"
    tool = default_tools(opendata=mission.context())["download_open_data"]
    with pytest.raises(ValueError) as first:
        tool.fn({"source": "fred", "params": {"id": "LMUNRRTTVNM156S"}}, "k1")
    assert "cannot be guessed" in str(first.value) and "search_open_data" in str(first.value)
    with pytest.raises(ValueError, match="already failed"):
        tool.fn({"source": "fred", "params": {"series_id": "LMUNRRTTVNM156S"}}, "k2")
    assert served["calls"] == 1


def test_ilostat_builds_its_sdmx_address_with_the_period_filters():
    url = sources.build_url("ilostat_sdmx", {"dataflow": "DF_UNE_DEAP_SEX_AGE_RT",
                                             "key": "VNM.Q.UNE_DEAP_RT.SEX_T.AGE_YTHADULT_YGE15", "start_period": "2011-Q1"})
    assert url == ("https://sdmx.ilo.org/rest/data/ILO,DF_UNE_DEAP_SEX_AGE_RT,1.0/VNM.Q.UNE_DEAP_RT.SEX_T.AGE_YTHADULT_YGE15"
                   "?format=csv&startPeriod=2011-Q1")
    with pytest.raises(ValueError, match="dataflow"):
        sources.build_url("ilostat_sdmx", {"dataflow": "UNE", "key": "VNM.Q"})


def test_a_dbnomics_series_lands_as_a_period_value_csv_with_the_mirror_date(served, mission):
    import json as _json
    served["content_type"] = "application/json"
    served["body"] = _json.dumps({"series": {"docs": [{
        "series_code": "VNM.Q", "series_name": "Viet Nam - Quarterly", "@frequency": "quarterly",
        "indexed_at": "2024-02-20T03:34:29Z", "period": ["2011-Q1", "2011-Q2"], "period_start_day": ["2011-01-01", "2011-04-01"],
        "value": [1.352, "NA"]}]}}).encode()
    tool = default_tools(opendata=mission.context())["download_open_data"]
    out = tool.fn({"source": "dbnomics", "params": {"provider": "ILO", "dataset": "UNE_DEAP_SEX_AGE_RT", "series": "VNM.Q"}}, "k")
    assert out["columns"] == ["period", "period_start_day", "value"]
    assert out["row_count"] == 2
    assert out["mirror"]["mirror_indexed_at"].startswith("2024-02-20")
    body = mission.store.path(out["dataset_id"]).read_text()
    assert "2011-Q2,2011-04-01,\n" in body, "a missing value stays empty, never zero"


def test_catalogue_search_lists_datasets_then_series_with_the_exact_download_call(monkeypatch):
    from prophet_agent.opendata import catalogue
    pages = {
        "search": {"results": {"docs": [{"provider_code": "ILO", "code": "UNE_DEAP_SEX_AGE_RT", "name": "Unemployment rate",
                                         "nb_series": 9}]}},
        "series": {"series": {"docs": [{"series_code": "VNM.BA_1788.AGE_YTHADULT_YGE15.SEX_T.Q", "@frequency": "quarterly",
                                        "series_name": "Viet Nam - 15+ - Total - Quarterly"}]}},
    }
    monkeypatch.setattr(catalogue, "_get", lambda url: pages["series" if "/series/" in url else "search"])
    first = catalogue.search("Viet Nam unemployment rate")
    assert first["datasets"][0]["direct"]["dataflow"] == "DF_UNE_DEAP_SEX_AGE_RT"
    assert first["datasets"][0]["next"]["args"]["dataset"] == "ILO/UNE_DEAP_SEX_AGE_RT"
    second = catalogue.search("Viet Nam", "ILO/UNE_DEAP_SEX_AGE_RT")
    call = second["series"][0]["download"]
    assert call == {"tool": "download_open_data", "args": {"source": "dbnomics", "params": {
        "provider": "ILO", "dataset": "UNE_DEAP_SEX_AGE_RT", "series": "VNM.BA_1788.AGE_YTHADULT_YGE15.SEX_T.Q"}}}
    with pytest.raises(ValueError, match="PROVIDER/DATASET"):
        catalogue.search("x", "not a dataset ref")


def test_series_search_puts_the_total_at_the_asked_frequency_first_and_names_the_ilostat_call(monkeypatch):
    """Round 20 (VNUNEMP): ten searches before the 15+ total turned up, and the stale mirror copy was downloaded."""
    from prophet_agent.opendata import catalogue
    codes = ["VNM.BA_1788.AGE_10YRBANDS_Y15-24.SEX_F.A", "VNM.BA_1788.AGE_10YRBANDS_TOTAL.SEX_F.Q",
             "VNM.BA_1788.AGE_YTHADULT_YGE15.SEX_T.A", "VNM.BA_1788.AGE_10YRBANDS_TOTAL.SEX_T.Q",
             "VNM.BA_1788.AGE_YTHADULT_YGE15.SEX_T.Q"]
    seen = []

    def get(url):
        seen.append(url)
        return {"series": {"docs": [{"series_code": c} for c in codes]}}

    monkeypatch.setattr(catalogue, "_get", get)
    found = catalogue.search("Viet Nam quarterly unemployment rate seasonally adjusted", "ILO/UNE_DEAP_SEX_AGE_RT")
    assert "q=Viet%20Nam&" in seen[0]          # the measure's words do not narrow the series match away
    order = [s["series"] for s in found["series"]]
    assert order[:2] == ["VNM.BA_1788.AGE_YTHADULT_YGE15.SEX_T.Q", "VNM.BA_1788.AGE_10YRBANDS_TOTAL.SEX_T.Q"]
    assert order[-1].endswith(".A")
    first = found["series"][0]["direct_download"]["args"]
    assert first == {"source": "ilostat_sdmx", "params": {"dataflow": "DF_UNE_DEAP_SEX_AGE_RT",
                                                          "key": "VNM.Q.UNE_DEAP_RT.SEX_T.AGE_YTHADULT_YGE15"}}
    # a band total is asked of ILOSTAT as the 15+ total, the only all-ages code its SDMX service answers
    assert found["series"][1]["direct_download"]["args"]["params"]["key"] == "VNM.Q.UNE_DEAP_RT.SEX_T.AGE_YTHADULT_YGE15"
    assert catalogue.ilostat_call("UNE_DEAP_SEX_AGE_RT", "VNM.Q") is None


def test_search_open_data_is_offered_without_a_mission_and_is_read_only():
    tool = default_tools()["search_open_data"]
    assert tool.idempotent is True and tool.doc


def _mirror_doc(code, periods, values):
    import json as _json
    return _json.dumps({"series": {"docs": [{
        "series_code": code, "series_name": "x", "@frequency": "quarterly", "indexed_at": "2024-02-20T03:34:29Z",
        "period": periods, "period_start_day": [f"{p[:4]}-{3 * (int(p[-1]) - 1) + 1:02d}-01" for p in periods],
        "value": values}]}}).encode()


def test_a_stale_ilo_mirror_copy_is_fetched_from_ilostat_itself(monkeypatch, mission):
    """Round 20 (AUUNEMP, 2026-11-27): the mirror's ILO copy ended in December 2023 and the answer called it the latest
    figure; ILOSTAT itself had October 2026. A stale ILO copy is re-fetched from ILOSTAT, and the result says so."""
    from datetime import date
    from prophet_agent.tools import opendata_tools as ot
    seen = []
    ilostat_csv = (b"DATAFLOW,REF_AREA,FREQ,MEASURE,SEX,AGE,TIME_PERIOD,OBS_VALUE\n"
                   b"ILO:DF_UNE_DEAP_SEX_AGE_RT(1.0),VNM,Q,UNE_DEAP_RT,SEX_T,AGE_YTHADULT_YGE15,2026-Q2,1.61\n")

    def handler(request):
        seen.append(str(request.url))
        if "sdmx.ilo.org" in request.headers.get("host", "") + str(request.url):
            return httpx.Response(200, headers={"content-type": "text/csv"}, content=ilostat_csv)
        return httpx.Response(200, headers={"content-type": "application/json"},
                              content=_mirror_doc("VNM.BA_1788.AGE_YTHADULT_YGE15.SEX_T.Q", ["2023-Q2", "2023-Q3"], [1.58, 1.67]))

    monkeypatch.setattr(fetch, "open_client", lambda timeout_s: httpx.Client(transport=httpx.MockTransport(handler),
                                                                              follow_redirects=False))
    monkeypatch.setattr(netguard, "_default_resolver", lambda host, port: [PUBLIC])
    monkeypatch.setattr(ot, "_today", lambda: date(2026, 11, 27))
    tool = default_tools(opendata=mission.context())["download_open_data"]
    out = tool.fn({"source": "dbnomics", "params": {"provider": "ILO", "dataset": "UNE_DEAP_SEX_AGE_RT",
                                                    "series": "VNM.BA_1788.AGE_YTHADULT_YGE15.SEX_T.Q"}}, "k")
    assert out["source"] == "ilostat_sdmx" and "ILOSTAT itself" in out["rerouted"]
    assert any("VNM.Q.UNE_DEAP_RT.SEX_T.AGE_YTHADULT_YGE15" in u for u in seen)
    assert "2026-Q2" in mission.store.path(out["dataset_id"]).read_text()


def test_a_stale_rba_mirror_copy_is_fetched_from_the_rba_successor_table(monkeypatch, mission):
    """Round 21 (AURATE, 2026-11-27): the mirror's RBA F13 cash rate ended 2024-01-31, a day-dated period that the age rule
    did not read, and the forecast started in February 2024. The copy is now judged by its frequency and re-fetched from the
    RBA's F1.1 table, which carries the same rate to October 2026."""
    import json as _json
    from datetime import date
    from prophet_agent.tools import opendata_tools as ot
    seen = []
    mirror = _json.dumps({"series": {"docs": [{
        "series_code": "FOOIRATCR", "series_name": "Australia Target Cash Rate", "@frequency": "monthly",
        "indexed_at": "2025-01-30T11:00:10Z", "period": ["2023-12-31", "2024-01-31"],
        "period_start_day": ["2023-12-31", "2024-01-31"], "value": [4.35, 4.35]}]}}).encode()
    rba = ("﻿F1.1 INTEREST RATES AND YIELDS\r\nTitle,Cash Rate Target\r\nUnits,Per cent\r\nSeries ID,FIRMMCRT\r\n"
           "30/09/2026,4.36\r\n31/10/2026,4.60\r\n").encode("utf-8")

    def handler(request):
        seen.append(str(request.url))
        if "rba.gov.au" in request.headers.get("host", "") + str(request.url):
            return httpx.Response(200, headers={"content-type": "application/octet-stream"}, content=rba)
        return httpx.Response(200, headers={"content-type": "application/json"}, content=mirror)

    monkeypatch.setattr(fetch, "open_client", lambda timeout_s: httpx.Client(transport=httpx.MockTransport(handler),
                                                                              follow_redirects=False))
    monkeypatch.setattr(netguard, "_default_resolver", lambda host, port: [PUBLIC])
    monkeypatch.setattr(ot, "_today", lambda: date(2026, 11, 27))
    tool = default_tools(opendata=mission.context())["download_open_data"]
    out = tool.fn({"source": "dbnomics", "params": {"provider": "RBA", "dataset": "F13", "series": "FOOIRATCR"}}, "k")
    assert out["source"] == "rba_cash_rate" and "RBA's own statistics table" in out["rerouted"]
    assert "f1.1" in out["rerouted"] and "FIRMMCRT" in out["rerouted"]
    assert any(u.endswith("/statistics/tables/csv/f1.1-data.csv") for u in seen)
    assert mission.store.path(out["dataset_id"]).read_text().splitlines() == ["date,FIRMMCRT", "2026-09-30,4.36",
                                                                             "2026-10-31,4.60"]


def test_a_stale_mirror_copy_that_cannot_be_rerouted_says_how_old_it_is(served, mission, monkeypatch):
    from datetime import date
    from prophet_agent.tools import opendata_tools as ot
    monkeypatch.setattr(ot, "_today", lambda: date(2026, 11, 27))
    served["content_type"] = "application/json"
    served["body"] = _mirror_doc("AUS.Q", ["2023-Q3", "2023-Q4"], [3.7, 3.9])
    tool = default_tools(opendata=mission.context())["download_open_data"]
    out = tool.fn({"source": "dbnomics", "params": {"provider": "OECD", "dataset": "DF_X", "series": "AUS.Q"}}, "k")
    assert "ends 2023-Q4" in out["stale"] and "latest" in out["stale"]
    fresh = ot._stale_mirror({"last_period": "2026-Q2"})
    assert fresh is None


def test_a_commodity_search_names_the_world_bank_workbook_first(monkeypatch):
    """Live GOLD (round 20261128-063203): the search found an INSEE series that stopped in 2017; the World Bank's monthly
    workbook had gold to October 2026 and was never called."""
    from prophet_agent.opendata import catalogue

    def down(url):
        raise RuntimeError("HTTP 404")
    monkeypatch.setattr(catalogue, "_get", down)
    out = catalogue.search("gold price US dollars per troy ounce monthly")
    assert out["direct"][0]["call"]["args"]["source"] == "world_bank_pink_sheet"
    assert "direct holds a source" in out["note"]
    assert "call it first" not in out["note"]
    direct = catalogue.search("RBA cash rate target")["direct"]           # the history first (round 20261129-111603)
    assert direct[0]["call"]["args"]["source"] == "rba_cash_rate"
    assert direct[1]["call"] == {"tool": "market_benchmark", "args": {"kind": "au_cash_rate"}}
    with pytest.raises(RuntimeError):
        catalogue.search("Viet Nam unemployment rate")


def test_a_request_that_came_back_stale_is_not_sent_again_in_the_same_mission(served, mission, monkeypatch):
    """Audit 2026-12-20 (INFL_UK run 3): the planner was told the OECD mirror ended 2023-12, then downloaded the same stale
    request twice more and never tried another source. The same stale request is refused, and the refusal names the other
    sources to try."""
    from datetime import date
    from prophet_agent.tools import opendata_tools as ot
    monkeypatch.setattr(ot, "_today", lambda: date(2026, 12, 20))
    served["content_type"] = "application/json"
    served["body"] = _mirror_doc("GBR.CPI", ["2023-10", "2023-11", "2023-12"], [4.1, 4.2, 4.2])
    tool = default_tools(opendata=mission.context())["download_open_data"]
    args = {"source": "dbnomics", "params": {"provider": "OECD", "dataset": "MEI", "series": "GBR.CPALTT01.GY.M"}}
    first = tool.fn(args, "k1")
    assert "ends 2023-12" in first["stale"]
    calls_after_first = served["calls"]
    with pytest.raises(ValueError) as refused:
        tool.fn(args, "k2")
    assert served["calls"] == calls_after_first, "the stale request is not sent again"
    assert "stale" in str(refused.value) and "ons_timeseries" in str(refused.value)
    assert "Use another source" not in str(refused.value)


def test_the_stale_hint_names_the_ons_timeseries_source_for_uk_figures(served, mission, monkeypatch):
    from datetime import date
    from prophet_agent.tools import opendata_tools as ot
    monkeypatch.setattr(ot, "_today", lambda: date(2026, 12, 20))
    served["content_type"] = "application/json"
    served["body"] = _mirror_doc("GBR.CPI", ["2023-11", "2023-12"], [4.2, 4.2])
    tool = default_tools(opendata=mission.context())["download_open_data"]
    out = tool.fn({"source": "dbnomics", "params": {"provider": "OECD", "dataset": "MEI", "series": "GBR.CPALTT01.GY.M"}}, "k")
    assert "ons_timeseries" in out["stale"]



def test_a_stale_request_that_was_rerouted_to_the_provider_is_not_blocked(monkeypatch, mission):
    """A stale ILO mirror copy is re-fetched from ILOSTAT, which returned fresh data. A repeat of the same request is not
    refused as stale, and nothing is marked stale for it."""
    from datetime import date
    from prophet_agent.tools import opendata_tools as ot
    ilostat_csv = (b"DATAFLOW,REF_AREA,FREQ,MEASURE,SEX,AGE,TIME_PERIOD,OBS_VALUE\n"
                   b"ILO:DF_UNE_DEAP_SEX_AGE_RT(1.0),VNM,Q,UNE_DEAP_RT,SEX_T,AGE_YTHADULT_YGE15,2026-Q2,1.61\n")

    def handler(request):
        if "sdmx.ilo.org" in request.headers.get("host", "") + str(request.url):
            return httpx.Response(200, headers={"content-type": "text/csv"}, content=ilostat_csv)
        return httpx.Response(200, headers={"content-type": "application/json"},
                              content=_mirror_doc("VNM.BA_1788.AGE_YTHADULT_YGE15.SEX_T.Q", ["2023-Q2", "2023-Q3"], [1.58, 1.67]))

    monkeypatch.setattr(fetch, "open_client", lambda timeout_s: httpx.Client(transport=httpx.MockTransport(handler),
                                                                              follow_redirects=False))
    monkeypatch.setattr(netguard, "_default_resolver", lambda host, port: [PUBLIC])
    monkeypatch.setattr(ot, "_today", lambda: date(2026, 11, 27))
    ctx = mission.context()
    live_before = None
    tool = default_tools(opendata=ctx)["download_open_data"]
    args = {"source": "dbnomics", "params": {"provider": "ILO", "dataset": "UNE_DEAP_SEX_AGE_RT",
                                             "series": "VNM.BA_1788.AGE_YTHADULT_YGE15.SEX_T.Q"}}
    out = tool.fn(args, "k1")
    assert out["source"] == "ilostat_sdmx"
    again = tool.fn(args, "k2")          # must not raise the stale refusal
    assert again["source"] == "ilostat_sdmx"
