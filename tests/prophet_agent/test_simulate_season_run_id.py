"""Round 20261207-100906 (EPL, mission c598d2d2): replay of the stored failure. simulate_season was refused five times with "source
needs run_id (the 32-character id of the analysis run that wrote the file)" for these argument shapes (stored tool_calls rows 23,
26, 32, 64, 70): {"file": "in/epl-2026-GMTStandardTime.csv", "run_id": "2"} (a file the mission downloaded, a run id made up) and
history entries {"file": "https://football-data.co.uk/mmz4281/2526/E0.csv"} (a season address, no run). The tool now reads
each as what it names, and a refusal says how to pass a run and which runs the mission has."""
import pytest

from prophet_agent.runtime import goal
from prophet_agent.tools import series_io
from prophet_agent.tools.sports_tool import _named_text, simulate_season_tool

FIXTURES_FILE = "epl-2026-GMTStandardTime.csv"
TEAMS = ["Arsenal", "Coventry", "Hull", "Man Utd"]
ROWS = ["date,home,away,home_goals,away_goals"]
for _n, (_h, _a) in enumerate((h, a) for _ in range(3) for h in TEAMS for a in TEAMS if h != a):
    ROWS.append(f"2026-{8 + _n // 28:02d}-{1 + _n % 28:02d},{_h},{_a},{(_n * 7) % 4},{(_n * 5) % 3}")
CSV = "\n".join(ROWS) + "\n"


@pytest.fixture
def datasets(tmp_path):
    path = tmp_path / FIXTURES_FILE
    path.write_text(CSV, encoding="utf-8")
    return {FIXTURES_FILE: path}


def test_a_mission_file_given_as_run_id_and_file_is_read_as_the_file(datasets):
    text, name = _named_text({"file": f"in/{FIXTURES_FILE}", "run_id": "2"}, datasets, "fixtures")
    assert text == CSV and name == FIXTURES_FILE


def test_a_season_address_given_as_a_file_object_is_read_as_the_address(monkeypatch, datasets):
    monkeypatch.setattr("prophet_agent.tools.sports_tool._fetch", lambda url: b"Date,HomeTeam,AwayTeam\n")
    url = "https://football-data.co.uk/mmz4281/2526/E0.csv"
    text, name = _named_text({"file": url}, datasets, "history")
    assert name == "E0_2526.csv" and text.startswith("Date")


def test_the_refusal_says_how_to_pass_a_run_and_which_argument(datasets):
    with pytest.raises(ValueError) as exc:
        _named_text({"file": "out/nothing.csv", "run_id": "2"}, datasets, "fixtures")
    msg = str(exc.value)
    assert msg.startswith("source needs run_id")           # the signature the stall and repeat checks know
    assert "fixtures has run_id '2'" in msg and '"run_id": "<32 lowercase hex characters>"' in msg
    assert FIXTURES_FILE in msg                              # the mission's own files, named as plain text


def test_a_real_run_id_still_needs_its_file(tmp_path, monkeypatch, datasets):
    monkeypatch.setattr(series_io, "SANDBOX_ROOT", tmp_path / "runs")
    with pytest.raises(ValueError, match="no run"):
        _named_text({"file": "out/x.csv", "run_id": "a" * 32}, datasets, "fixtures")


def test_the_tool_call_of_the_failed_step_now_runs(datasets):
    tool = simulate_season_tool(datasets)
    args = {"results": {"file": f"in/{FIXTURES_FILE}", "run_id": "2"}, "simulations": 200, "seed": 1, "backtest": False,
            "availability": False}
    out = tool.fn(args, "test-key")
    assert out["sport"] == "football"


def test_the_goal_loop_names_the_missions_runs_in_the_refusal():
    run_a, run_b = "a" * 32, "b" * 32
    history = [
        {"kind": "tool", "tool": "sandbox_python", "result": {"run_id": run_a, "files": ["out/current_standings.csv (1 KB)"]}},
        {"kind": "tool", "tool": "sandbox_python", "result": {"run_id": run_b, "files": ["out/epl_2026_27_fixtures.csv (2 KB)"]}},
    ]
    obs = {"kind": "tool", "tool": "simulate_season", "args": {}, "error": series_io.run_id_refusal({"run_id": "2"}, "fixtures")}
    goal._run_id_help(obs, history)
    assert f"{run_b}: out/epl_2026_27_fixtures.csv" in obs["error"]
    assert obs["error"].index(run_b) < obs["error"].index(run_a)          # newest first
    again = obs["error"]
    goal._run_id_help(obs, history)
    assert obs["error"] == again                                          # a repeat of the refusal is not extended twice


def test_no_runs_leaves_the_refusal_as_it_was():
    obs = {"kind": "tool", "tool": "simulate_season", "args": {}, "error": series_io.run_id_refusal(None)}
    before = obs["error"]
    goal._run_id_help(obs, [])
    assert obs["error"] == before
