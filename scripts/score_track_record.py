#!/usr/bin/env python
"""Score the live forecast record (data/track_record/forecasts.jsonl) against what has since been published.

Reads each target's observed series keyless (the same readers the API's daily refresh uses: the RBA tables for the cash rate and
Australian unemployment, the S&P 500 monthly splice, the Vietnam statistics office's quarterly rate, the World Bank Pink Sheet's
monthly gold average), skips a target whose source fails, and writes the scorecard (data/track_record/scorecard.json: skill
against a no-change guess, the 10-90 range, the interval score and distinct target-months, by months ahead) and the older
scores file. Run: PYTHONPATH=src .venv/bin/python scripts/score_track_record.py
"""
from __future__ import annotations

import json
import sys

from prophet_agent.runtime import scorecard, track_record
from prophet_agent.runtime import outcome_record, scorecard_sources


def main() -> int:
    obs, failed = scorecard_sources.observed()
    outcomes = outcome_record.score(outcome_record.read(), scorecard_sources._get)
    doc = scorecard.run(obs, failed, legacy_path=track_record.SCORES, outcomes=outcomes)
    print(json.dumps(doc, indent=1, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
