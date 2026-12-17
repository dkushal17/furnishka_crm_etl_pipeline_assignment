"""Data-quality checks: they count and report, and never change a row or a routing decision."""
import sys
from datetime import date
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from checks import _month_day, quality_checks, write_quality_report  # noqa: E402
from extract import extract_all  # noqa: E402
from pipeline import transform  # noqa: E402
from settings import load_settings  # noqa: E402

S = load_settings()
TODAY = S["today"]


@pytest.fixture(scope="module")
def real():
    raw = extract_all(ROOT / "data" / "raw")
    tables = transform(raw, S, TODAY)
    return raw, tables


def small(activity_raw="05/03/2026", activity_clean="2026-03-05", created="2026-04-01"):
    """One lead, one activity, one order, one ticket: enough to trip each check on purpose."""
    leads = pd.DataFrame({"lead_id": ["L1"], "created_date": [created]})
    acts = pd.DataFrame({"activity_id": ["A1"], "lead_id": ["L1"], "activity_type": ["call"],
                         "activity_date": [activity_clean], "source_row": [1]})
    orders = pd.DataFrame({"order_id": ["O1"], "lead_id": ["L1"], "order_date": ["2026-02-01"]})
    tickets = pd.DataFrame({"ticket_id": ["T1"], "lead_id": ["L1"], "opened_date": ["2026-03-10"],
                            "status": ["Open"], "source_row": [1]})
    raw = {"activities": pd.DataFrame({"source_row": [1], "activity_date": [activity_raw]}),
           "tickets": pd.DataFrame({"source_row": [1], "opened_date": ["2026-03-10"]})}
    tables = {"clean_leads": leads, "clean_activities": acts, "clean_orders": orders, "clean_tickets": tickets}
    return raw, tables


def test_month_day_reads_the_other_way():
    assert _month_day("05/03/2026") == "2026-05-03"
    assert _month_day(" 1/9/2026 ") == "2026-01-09"


def test_real_counts_match_the_profiling(real):
    q = quality_checks(*real, TODAY)
    assert q["created_date_after_order_and_ticket"]["count"] == 16
    assert "12 customers" in q["created_date_after_order_and_ticket"]["meaning"]
    assert q["ticket_before_first_order"]["count"] == 23
    assert q["order_before_lead_created"]["count"] == 35


def test_real_ambiguous_dates_never_fit_only_month_day(real):
    q = quality_checks(*real, TODAY)["ambiguous_date_reads_month_day"]
    assert q["count"] == 0
    assert "'only_day_month': 17" in q["meaning"] and "'both': 11" in q["meaning"]


def test_there_are_four_checks(real):
    assert list(quality_checks(*real, TODAY)) == [
        "created_date_after_order_and_ticket", "ticket_before_first_order",
        "order_before_lead_created", "ambiguous_date_reads_month_day"]


def test_checks_never_change_the_tables(real):
    raw, tables = real
    before = {name: df.copy() for name, df in tables.items()}
    quality_checks(raw, tables, TODAY)
    for name, df in tables.items():
        pd.testing.assert_frame_equal(df, before[name])


def test_each_check_fires_on_a_made_up_row():
    q = quality_checks(*small(), date(2026, 11, 16))
    assert "activity_before_lead_created" not in q                   # expected behaviour, not checked
    assert q["created_date_after_order_and_ticket"]["count"] == 1    # order 02-01, ticket 03-10, created 04-01
    assert q["ticket_before_first_order"]["count"] == 0              # ticket is after the order
    assert q["order_before_lead_created"]["count"] == 1
    dates = q["ambiguous_date_reads_month_day"]
    assert dates["count"] == 1                                       # only 2026-05-03 is possible
    assert dates["level"] == "warning" and "source_row 1" in dates["examples"][0]


def test_unambiguous_dates_are_not_checked():
    q = quality_checks(*small(activity_raw="25/03/2026", activity_clean="2026-03-25"), date(2026, 11, 16))
    assert "'only_month_day': 0" in q["ambiguous_date_reads_month_day"]["meaning"]
    assert "'neither': 0" in q["ambiguous_date_reads_month_day"]["meaning"]


def test_levels_are_note_or_warning(real):
    for check in quality_checks(*real, TODAY).values():
        assert check["level"] in {"note", "warning"}


def test_report_is_a_markdown_table(real, tmp_path):
    path = tmp_path / "report.md"
    write_quality_report(quality_checks(*real, TODAY), path, TODAY)
    text = path.read_text(encoding="utf-8")
    assert "# Data-quality report (run 2026-11-16)" in text
    assert "| `created_date_after_order_and_ticket` | warning | 16 |" in text
