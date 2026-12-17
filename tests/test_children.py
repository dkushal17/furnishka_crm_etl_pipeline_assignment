import sys
from datetime import date
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from clean import clean_child_fields, clean_lead_fields  # noqa: E402
from extract import extract_all  # noqa: E402
from quality import ReconciliationError, attach_children, dedupe_leads, quarantine_leads  # noqa: E402

TODAY = date(2026, 11, 16)
ID_MAP = pd.DataFrame({"duplicate_id": ["L1", "L2", "L9"], "kept_id": ["L1", "L2", "L1"],
                       "reason": ["kept", "kept", "duplicate_email"]})


def activity(aid, lead, when="2026-11-01", kind="call", row=1):
    return {"source_row": row, "activity_id": aid, "lead_id": lead, "activity_type": kind, "activity_date": when}


def frames(activities):
    empty = {"opportunities": pd.DataFrame(columns=["source_row", "opp_id", "lead_id", "stage", "amount", "close_date"]),
             "orders": pd.DataFrame(columns=["source_row", "order_id", "lead_id", "order_date", "amount", "contract_end_date"]),
             "tickets": pd.DataFrame(columns=["source_row", "ticket_id", "lead_id", "opened_date", "status", "severity"])}
    return {"activities": pd.DataFrame(activities), **empty}


def run(activities, rejected=()):
    return attach_children(clean_child_fields(frames(activities)), ID_MAP, rejected, TODAY)


def test_child_of_a_duplicate_lead_moves_to_the_kept_lead():
    clean, _ = run([activity("A1", "L9")])
    row = clean["activities"].iloc[0]
    assert row["lead_id"] == "L1" and row["source_lead_id"] == "L9"   # moved, and the old id is remembered


def test_repeated_row_is_rejected_the_first_copy_is_kept():
    clean, rejects = run([activity("A1", "L1", row=1), activity("A1", "L1", row=2)])
    assert len(clean["activities"]) == 1
    assert rejects[["source_id", "source_row", "reason_code"]].values.tolist() == [["A1", 2, "duplicate_row"]]


def test_orphan_is_rejected_with_a_reason():
    _, rejects = run([activity("A1", "L7771")])
    assert rejects["reason_code"].tolist() == ["orphan_lead"]


def test_child_of_a_quarantined_lead_is_rejected_not_called_an_orphan():
    _, rejects = run([activity("A1", "L8000")], rejected=["L8000"])
    assert rejects["reason_code"].tolist() == ["lead_rejected"]


def test_future_activity_is_rejected_but_today_is_kept():
    clean, rejects = run([activity("A1", "L1", "2026-11-17"), activity("A2", "L1", "2026-11-16")])
    assert clean["activities"]["activity_id"].tolist() == ["A2"]
    assert rejects["reason_code"].tolist() == ["future_dated"]


def test_activity_with_unreadable_date_is_rejected():
    _, rejects = run([activity("A1", "L1", "31/02/2026")])
    assert rejects["reason_code"].tolist() == ["unreadable_value"]


def test_each_row_has_only_one_reason():
    # Repeated AND orphan: it is counted once, as the first reason that applies.
    clean, rejects = run([activity("A1", "L7771", row=1), activity("A1", "L7771", row=2)])
    assert sorted(rejects["reason_code"]) == ["duplicate_row", "orphan_lead"]
    assert len(clean["activities"]) + len(rejects) == 2


def test_reconciliation_would_stop_a_run_that_loses_rows(monkeypatch):
    import quality
    monkeypatch.setattr(quality, "make_rejects", lambda *a, **k: pd.DataFrame(columns=quality.REJECT_COLUMNS))
    with pytest.raises(ReconciliationError):
        run([activity("A1", "L7771")])   # the orphan is dropped but no reject row is written


def test_real_data_counts_match_the_profile():
    raw = extract_all(ROOT / "data" / "raw")
    after_q, lead_rejects = quarantine_leads(clean_lead_fields(raw["leads"]))
    _, id_map = dedupe_leads(after_q)
    clean, rejects = attach_children(clean_child_fields(raw), id_map, lead_rejects["source_id"], TODAY)
    counts = rejects.groupby(["source_table", "reason_code"]).size().to_dict()
    assert counts == {("activities", "duplicate_row"): 6, ("activities", "future_dated"): 4,
                      ("activities", "lead_rejected"): 5, ("activities", "orphan_lead"): 6,
                      ("orders", "orphan_lead"): 2, ("tickets", "orphan_lead"): 1}
    assert {t: len(d) for t, d in clean.items()} == {"activities": 942, "opportunities": 99, "orders": 66, "tickets": 81}
    a = clean["activities"]
    assert int((a["lead_id"] != a["source_lead_id"]).sum()) == 20           # the 20 moved activities
    assert (a["lead_id"] == "L0027").sum() == 2                              # L0027 now has L9004's history
    assert clean["orders"]["lead_id"].nunique() == 62                        # 62 customers
