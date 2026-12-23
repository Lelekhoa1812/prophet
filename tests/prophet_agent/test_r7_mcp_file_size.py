"""The MCP bridge checks a file's size before it reads the file (round 7, item 5)."""
from __future__ import annotations

from pathlib import Path

import pytest

from prophet_agent import mcp_server


def test_an_oversized_file_is_refused_before_it_is_read(tmp_path, monkeypatch):
    big = tmp_path / "big.csv"
    big.write_bytes(b"a,b\n" * 100)
    monkeypatch.setattr(mcp_server, "MAX_BYTES", 50)

    def no_read(self, *a, **k):
        raise AssertionError("the file was read")

    monkeypatch.setattr(Path, "read_bytes", no_read)
    with pytest.raises(mcp_server.ProphetError) as exc:
        mcp_server._local_file(str(big))
    assert "big.csv" in str(exc.value) and "larger" in str(exc.value)


def test_a_file_within_the_limit_is_returned(tmp_path):
    small = tmp_path / "small.csv"
    small.write_bytes(b"a,b\n1,2\n")
    given, real = mcp_server._local_file(str(small))
    assert real.read_bytes() == b"a,b\n1,2\n"
