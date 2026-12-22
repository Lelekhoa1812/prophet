name: league_season
title: Forecasting a league or season
summary: Results, expected goals, prices and fixtures, run through a season simulation and checked against markets.
aliases: league-season

# Forecasting a league or season

Use simulate_season, not timesfm_forecast, for a league table.

1. **Results and fixtures.** Fetch match results (date, home, away, scores) with download_web_data. fixturedownload.com holds a season's played and remaining matches, for example `https://fixturedownload.com/download/epl-2026-GMTStandardTime.csv` (the year is the season's start). Compare the last match date with today, and prefer the fuller file.
2. **Football detail.** `football-data.co.uk/mmz4281/<YYZZ>/E0.csv` (E0 Premier League, E1 Championship, SP1, D1, I1, F1; 2627 for 2026/27) carries expected goals and closing prices per match. Fetch this season and the two before it.
3. **Simulate.** simulate_season with sport `football`, or `win_loss` where there are no draws; `results` is this season's file, `history` the earlier seasons only, `fixtures` the remaining matches. A dozen matches of goals mostly measure luck, so do not rely on this season's goals alone.
4. **Read it critically.** Look at `finishing` for clubs whose results run ahead of their chances, and at the backtest against closing prices.
5. **Add what ratings cannot see.** Injuries, suspensions, a manager change, a crowded calendar, a points deduction. Pass each as an `adjustments` entry with its size, end date, reason and address.
6. **Compare with the market.** Pass bookmakers' outright prices as `outright` with `outright_source`. Explain any club you name where the model and the market differ by 10 points or more.
7. **Deliver.** Quote points, places and chances from the result, and name the charts it writes (league_forecast and league_paths). Never add ranges across teams.

The clubs are those in this season's data, not those you remember. A table is complete only when it holds every club: check it with state_table_claim (table_kind league, and expected_rows) and validate_table.

For a tournament, a race or a knockout with no simulation here, work from ratings, form, the draw, conditions and betting prices, and say that the chances are a judgement anchored on the market.
