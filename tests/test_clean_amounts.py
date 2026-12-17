import sys
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from clean import clean_amount_column, parse_amount  # noqa: E402
from extract import extract_all  # noqa: E402


@pytest.mark.parametrize("text, expected", [
    ("5000", 5000.0),
    ("$24,000", 24000.0),       # the dollar sign and comma are removed
    ("$120,000", 120000.0),
    ("24,000", 24000.0),
    ("$5000", 5000.0),
    ("  12,000 ", 12000.0),     # padded with spaces
    ("5000.50", 5000.5),
])
def test_amount_formats_become_numbers(text, expected):
    assert parse_amount(text) == expected


@pytest.mark.parametrize("text", ["", "   ", "abc", "$", "1,2,3", "12,0000", "1.2.3", "-500", "5000 USD", "EUR 100"])
def test_blank_or_unexpected_amounts_become_none(text):
    assert parse_amount(text) is None


def test_text_comparison_is_wrong_but_number_comparison_is_right():
    # Why we convert: as text "5000" > "24000" is True. As numbers it is False.
    assert "5000" > "24000"
    assert not parse_amount("5000") > parse_amount("$24,000")


def test_column_cleaning_counts_blank_and_bad_separately():
    cleaned = clean_amount_column(pd.Series(["5000", "", "abc", "$1,000"]), "test.amount")
    assert cleaned.isna().tolist() == [False, True, True, False]
    assert cleaned[0] == 5000.0 and cleaned[3] == 1000.0


def test_real_amounts_all_parse():
    frames = extract_all(ROOT / "data" / "raw")
    orders = clean_amount_column(frames["orders"]["amount"], "orders.amount")
    opps = clean_amount_column(frames["opportunities"]["amount"], "opportunities.amount")
    assert orders.notna().sum() == 68 and opps.notna().sum() == 99
    assert (orders.min(), orders.max()) == (5000.0, 120000.0)
    assert (opps.min(), opps.max()) == (5000.0, 120000.0)
    # 11 order amounts and 9 opportunity amounts were written like "$24,000"
    assert frames["orders"]["amount"].str.contains(r"\$").sum() == 11
    assert frames["opportunities"]["amount"].str.contains(r"\$").sum() == 9
