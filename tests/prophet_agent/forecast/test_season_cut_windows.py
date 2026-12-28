"""Season is measured on the prefix before the first window that actually runs.

season_cut used the requested origin count. A 104-point series at horizon 20 with 12 requested origins fits only four
windows, so the first origin still has 24 points, but the cut collapsed to 0 and choose_season saw an empty prefix.
"""
from prophet_agent.forecast.rolling import season_cut


def test_season_cut_uses_the_windows_that_fit_not_the_requested_count():
    # 104 points, horizon 20, 12 requested: min_hist 8, k = min(12, (104-8)//20) = 4, first origin at 104-80 = 24.
    assert season_cut(104, 20, 12) == 24


def test_season_cut_still_leaves_the_requested_windows_when_they_all_fit():
    # 200 points, horizon 10, 12 origins: 200 - 120 = 80.
    assert season_cut(200, 10, 12) == 80
