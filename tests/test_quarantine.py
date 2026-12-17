import sys
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from clean import clean_lead_fields  # noqa: E402
from extract import extract_all  # noqa: E402
from quality import ReconciliationError, quarantine_leads, reconcile  # noqa: E402


def lead(lead_id, email, phone, row):
    return {"source_row": row, "lead_id": lead_id, "first_name": "A", "last_name": "B", "email": email,
            "phone": phone, "company": "C", "company_size": "", "industry": "", "country": "India",
            "source": "Website", "lead_status": "New", "created_date": "2026-01-01", "owner": ""}


def small(rows):
    return clean_lead_fields(pd.DataFrame(rows))


def test_no_valid_email_and_no_valid_phone_is_rejected_with_reason():
    kept, rejects = quarantine_leads(small([lead("L1", "", "", 1), lead("L2", "bad@@x.com", "12345", 2)]))
    assert kept.empty
    assert rejects["reason_code"].tolist() == ["no_valid_contact"] * 2
    assert rejects["detail"].tolist() == ["email blank, phone blank", "email invalid, phone invalid"]
    assert rejects["source_row"].tolist() == [1, 2]


def test_bad_phone_alone_does_not_reject():
    kept, rejects = quarantine_leads(small([lead("L1", "ok@mail.com", "12345", 1)]))
    assert len(kept) == 1 and rejects.empty


def test_bad_email_alone_does_not_reject_if_phone_is_valid():
    kept, rejects = quarantine_leads(small([lead("L1", "no-at-sign.com", "(885) 555-6147", 1)]))
    assert len(kept) == 1 and rejects.empty


def test_real_data_quarantines_exactly_the_nine_expected_leads():
    leads = clean_lead_fields(extract_all(ROOT / "data" / "raw")["leads"])
    kept, rejects = quarantine_leads(leads)
    assert sorted(rejects["source_id"]) == ["L8000", "L8001", "L8002", "L8003", "L8004",
                                            "L8500", "L8501", "L8502", "L8503"]
    assert len(kept) == 250 and len(rejects) == 9
    assert len(kept) + len(rejects) == len(leads) == 259


def test_reconcile_passes_when_counts_add_up():
    reconcile("t", 259, 240, 9, merged=10)


def test_reconcile_stops_when_rows_are_missing():
    with pytest.raises(ReconciliationError, match="259 rows in"):
        reconcile("t", 259, 238, 9, merged=10)
