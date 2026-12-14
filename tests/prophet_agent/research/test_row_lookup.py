"""Row lookup for cited values (roadmap item 8, row mapping R1). Synthetic CSVs only."""
import hashlib

from prophet_agent.research.row_lookup import locate_row

TABLE = (b"date,rate,note\n"
         b"2026-11-01,4.10,\n"
         b"2026-12-01,4.35,hold\n"
         b"2027-01-01,4.10,\n")


def test_a_cited_date_and_value_name_the_row_that_holds_them():
    got = locate_row(TABLE, {"date": "2026-12-01", "rate": "4.35"})
    assert got["status"] == "found"
    assert got["row"] == 1
    assert got["span"] == f"{hashlib.sha256(TABLE).hexdigest()[:12]}:row[1]"


def test_numbers_match_by_value_not_spelling():
    assert locate_row(TABLE, {"date": "2026-12-01", "rate": "4.350"})["row"] == 1
    assert locate_row(TABLE, {"date": " 2026-12-01 ", "rate": "4.35"})["row"] == 1


def test_the_span_uses_the_hash_of_the_landed_file_when_given():
    got = locate_row(TABLE, {"date": "2026-11-01"}, sha256="ab" * 32)
    assert got["span"] == "ab" * 6 + ":row[0]"


def test_a_value_that_is_not_in_the_file_is_not_found_not_guessed():
    assert locate_row(TABLE, {"date": "2026-10-01", "rate": "4.10"}) == {"status": "not_found"}


def test_a_value_that_matches_two_rows_is_refused_not_given_a_row():
    got = locate_row(TABLE, {"rate": "4.10"})
    assert got["status"] == "ambiguous"
    assert got["rows"] == [0, 2]
    assert "span" not in got


def test_a_match_on_both_columns_resolves_the_ambiguity():
    assert locate_row(TABLE, {"rate": "4.10", "date": "2027-01-01"})["row"] == 2


def test_an_unknown_column_or_an_empty_match_is_refused():
    assert locate_row(TABLE, {"yield": "4.35"})["status"] == "refused"
    assert locate_row(TABLE, {})["status"] == "refused"
    assert locate_row(b"", {"date": "2026-12-01"})["status"] == "refused"


def test_a_file_that_is_not_text_is_refused():
    assert locate_row(b"\xff\xfe\x00bad", {"date": "x"})["status"] == "refused"
