"""Round 20261203-093650 (AURATE): a contract check's reason quoted the saved scan's break dates and the figure check then listed
those four dates as unverified figures of the answer, though the answer held none of them. The check's own reason is not read."""
from prophet_agent.runtime.goal import _ground_result

REASON = ("This answer states something the analysis output does not support: the answer places a level shift in 2020 "
          "(Two documented shifts, 2008 and 2020), but the saved scan's breaks are 4 level shifts (1992-04-30, 2008-12-31, "
          "2013-08-31, 2023-02-28); use the scan's dates [answer_shift_dates_match]")


def test_contract_reason_dates_are_not_unverified_figures():
    out = _ground_result({"status": "partial", "answer": "The cash rate path is flat.", "reason": REASON,
                          "contract_failures": ["answer_shift_dates_match"]}, [], "forecast the cash rate")
    assert "unverified" not in out


def test_a_lead_written_reason_is_still_read():
    out = _ground_result({"status": "partial", "answer": "The cash rate path is flat.",
                          "reason": "The draft still contains the unverified figure 45.2 with no tool output."},
                         [], "forecast the cash rate")
    assert out.get("unverified") == ["45.2"]
