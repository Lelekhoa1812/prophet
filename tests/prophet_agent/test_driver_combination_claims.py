"""Waiver review 2026-12-16: a sentence about the forecast combination or its centre is not a driver claim.

The driver-claim check read "adopted" in "The combination centre (...) was adopted" as a driver adoption, and with no driver
scan adopted it blocked the answer. The check now skips such a sentence only when it names no scored driver; a sentence that names
one is still checked against that driver's verdict. The fixture is the stored GOLD mission used by test_mission19_driver_quality.
"""
import copy

from prophet_agent.runtime import driver_quality as dq
from tests.prophet_agent.test_mission19_driver_quality import GOLD, hist


def _none_adopted():
    h = copy.deepcopy(hist(GOLD))
    for r in h[0]["full"]["drivers"]:
        r["verdict"]["decision"] = "reject"
    return h


def test_a_combination_adoption_that_names_no_driver_is_not_a_driver_claim():
    h = _none_adopted()
    sentence = "The combination centre (risk_index_model 27%, drift 26%, TimesFM 25%, naive 22%) was adopted."
    assert dq.check_driver_test_claims(sentence, h)["ok"]
    assert dq._false_win_lines(sentence, h) == []


def test_a_combination_sentence_still_blocks_when_it_names_a_driver_the_scan_did_not_adopt():
    h = _none_adopted()
    sentence = "The combination was adopted, and real rates (DFII10) won its test."
    assert not dq.check_driver_test_claims(sentence, h)["ok"]


def test_an_unnamed_driver_adoption_with_no_combination_word_still_blocks():
    h = _none_adopted()
    assert not dq.check_driver_test_claims("All researched drivers were adopted as covariates.", h)["ok"]


def test_a_table_row_about_the_combination_is_not_a_driver_claim_but_a_named_driver_row_is():
    h = _none_adopted()
    combo_row = "| Forecast | Combination of four models | Up | Yes | Adopted as the centre |"
    assert dq.check_driver_test_claims(combo_row, h)["ok"]
    driver_row = "| Real rates | US 10-yr real yield (DFII10) 2.79% | Yes | Won: MASE gain 4.2% |"
    assert not dq.check_driver_test_claims(driver_row, h)["ok"]
