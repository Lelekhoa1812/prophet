"""Round 20261212-212535 (AURATE): a finding citing an address that answered HTTP 404 was refused with "fetch the page
first", which the fetch guard refuses; the lead alternated between the two refusals until the stall rule ended the mission."""
from prophet_agent.runtime import prediction_quality as pq

DEAD = "https://www.rba.gov.au/speeches/2026/speech-2026-11-18.html"
OK = "https://www.rba.gov.au/media-releases/2026/"


def _history():
    return [
        {"kind": "subagent", "evidence": [
            {"kind": "tool", "tool": "web_fetch", "args": {"url": DEAD},
             "result": {"ok": False, "chars": 0, "note": "HTTP 404 (remembered from a fetch 5.7 hours ago)", "url": DEAD}}]},
        {"kind": "tool", "tool": "web_fetch", "args": {"url": OK},
         "result": {"ok": True, "url": OK, "text": "Monetary Policy Decision: cash rate target 4.35 per cent"}},
    ]


def test_a_failed_address_is_named_as_not_citable_and_fetching_is_not_advised():
    msg = pq.driver_evidence_refusal([{"family": "commodities_energy", "evidence": DEAD}], _history())
    assert f"{DEAD} cannot be cited: it answered HTTP 404" in msg
    assert "leave the finding out" in msg
    assert "fetch the page first" not in msg
    assert OK in msg


def test_an_unfetched_address_still_gets_the_fetch_advice():
    msg = pq.driver_evidence_refusal([{"family": "fiscal", "evidence": "https://budget.gov.au/bp1.pdf"}], _history())
    assert "fetch the page first" in msg and "cannot be cited" not in msg


def test_failed_addresses_reads_sub_agents_and_errors():
    hist = _history() + [{"kind": "tool", "tool": "web_fetch", "args": {"url": "https://x.org/a/"},
                          "error": "this address already answered HTTP 403 in this mission"}]
    got = pq.failed_addresses(hist)
    assert got == {DEAD: "answered HTTP 404", "https://x.org/a": "answered HTTP 403"}
