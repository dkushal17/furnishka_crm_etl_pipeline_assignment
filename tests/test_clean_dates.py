import sys
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from clean import clean_date_column, is_ambiguous_date, parse_date, slash_evidence  # noqa: E402
from extract import extract_all  # noqa: E402

DATE_COLUMNS = [("leads", "created_date"), ("activities", "activity_date"),
                ("opportunities", "close_date"), ("orders", "order_date"),
                ("orders", "contract_end_date"), ("tickets", "opened_date")]


@pytest.mark.parametrize("text, expected", [
    ("2026-09-01", "2026-09-01"),   # ISO
    ("01/09/2026", "2026-09-01"),   # slash = day/month: 1 September, NOT 9 January
    ("21/12/2025", "2025-12-21"),   # only valid as day/month
    ("01-Sep-2026", "2026-09-01"),  # DD-Mon-YYYY
    ("  2026-09-01 ", "2026-09-01"),  # padded with spaces
])
def test_three_formats_become_iso(text, expected):
    assert parse_date(text) == expected


@pytest.mark.parametrize("text", ["", "   ", "31/02/2026", "13/13/2026", "not a date", "2026-13-01"])
def test_blank_or_impossible_dates_become_none(text):
    assert parse_date(text) is None


def test_column_cleaning_counts_blank_and_bad_separately():
    series = pd.Series(["2026-01-05", "", "garbage", "05/01/2026"])
    cleaned = clean_date_column(series, "test.col")
    # pandas stores a missing text value as NaN, so check "is missing", not "== None".
    assert cleaned.isna().tolist() == [False, True, True, False]
    assert cleaned[0] == "2026-01-05" and cleaned[3] == "2026-01-05"


@pytest.mark.parametrize("text, expected", [
    ("01/09/2026", True),     # valid both ways: 1 Sep or 9 Jan
    ("25/05/2026", False),    # only day/month works
    ("12/25/2026", False),    # only month/day works (we would not read it as day/month)
    ("2026-09-01", False),    # ISO has one reading
    ("01-Sep-2026", False),   # month is spelled out
    ("", False),
])
def test_ambiguous_dates_are_marked(text, expected):
    assert is_ambiguous_date(text) is expected


def test_43_real_dates_are_ambiguous():
    frames = extract_all(ROOT / "data" / "raw")
    total = sum(int(frames[t][c].map(is_ambiguous_date).sum()) for t, c in DATE_COLUMNS)
    assert total == 43


def test_data_proves_slash_is_day_month():
    # Across the real files: 51 slash dates can only be day/month, none can only be month/day.
    frames = extract_all(ROOT / "data" / "raw")
    totals = {"slash_dates": 0, "first_over_12": 0, "second_over_12": 0}
    for table, column in DATE_COLUMNS:
        found = slash_evidence(frames[table][column])
        for key in totals:
            totals[key] += found[key]
    assert totals == {"slash_dates": 94, "first_over_12": 51, "second_over_12": 0}


def test_every_real_date_parses():
    frames = extract_all(ROOT / "data" / "raw")
    for table, column in DATE_COLUMNS:
        cleaned = clean_date_column(frames[table][column], f"{table}.{column}")
        assert cleaned.isna().sum() == 0, f"{table}.{column} has unreadable dates"
