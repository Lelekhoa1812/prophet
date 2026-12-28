"""The code-written view block must print stored GPR threats and acts, not only the headline GPR.

Mission 19 gold fixture 9fd7fbd6 stores gpr_threats 133.37 (57th, mid) and gpr_acts 113.27 (69th, high). The dashboard
already reads those parts; the finish view omitted them, so a gold answer could cite the headline GPR and hide that acts
were in a high regime.
"""
import json
from pathlib import Path

from prophet_agent.runtime import driver_quality as dq

GOLD = Path(__file__).parent / "fixtures" / "mission19" / "gold_9fd7fbd6.history.json"


def test_the_view_block_prints_stored_gpr_threats_and_acts():
    block = dq.view_block(json.loads(GOLD.read_text()), "gold")
    assert "geopolitical threats (GPR threats)" in block
    assert "133.37 in 2026-11" in block
    assert "57th percentile of ten years" in block
    assert "geopolitical acts (GPR acts)" in block
    assert "113.27 in 2026-11" in block
    assert "69th percentile of ten years" in block
    assert "regime high" in block
