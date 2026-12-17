import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from clean import clean_lead_fields  # noqa: E402
from extract import extract_all  # noqa: E402
from quality import dedupe_leads, quarantine_leads  # noqa: E402


def lead(lead_id, email, created="2026-01-01", phone="", owner="", row=1):
    return {"source_row": row, "lead_id": lead_id, "first_name": "A", "last_name": "B", "email": email,
            "phone": phone, "company": "C", "company_size": "", "industry": "", "country": "India",
            "source": "Website", "lead_status": "New", "created_date": created, "owner": owner}


def run(rows):
    return dedupe_leads(clean_lead_fields(pd.DataFrame(rows)))


def test_earliest_created_lead_is_kept_and_duplicate_is_mapped():
    kept, id_map = run([lead("L9", "a@x.com", "2026-11-12"), lead("L1", "a@x.com", "2026-01-05")])
    assert kept["lead_id"].tolist() == ["L1"]
    assert id_map.set_index("duplicate_id").loc["L9", "kept_id"] == "L1"


def test_spelling_differences_in_email_still_match():
    kept, _ = run([lead("L1", "A@X.com"), lead("L2", "  a@x.com ", "2026-02-02")])
    assert len(kept) == 1


def test_blank_fields_are_filled_but_filled_values_are_never_overwritten():
    kept, _ = run([lead("L1", "a@x.com", "2026-01-01", phone="", owner="m.chen"),
                   lead("L2", "a@x.com", "2026-02-01", phone="(885) 555-6147", owner="other")])
    row = kept.iloc[0]
    assert row["phone_clean"] == "8855556147" and row["phone_valid"]   # filled from the duplicate
    assert row["owner"] == "m.chen"                                   # kept value not overwritten


def test_same_created_date_keeps_the_lower_lead_id():
    kept, _ = run([lead("L2", "a@x.com", "2026-01-01"), lead("L1", "a@x.com", "2026-01-01")])
    assert kept["lead_id"].tolist() == ["L1"]


def test_blank_emails_are_never_merged_as_if_they_were_one_person():
    kept, id_map = run([lead("L1", "", phone="(885) 555-6147"), lead("L2", "", phone="(885) 555-6148")])
    assert len(kept) == 2 and (id_map["reason"] == "kept").all()


def test_identical_invalid_emails_are_not_merged():
    kept, _ = run([lead("L1", "a@b", phone="(885) 555-6147"), lead("L2", "a@b", phone="(885) 555-6148")])
    assert len(kept) == 2


def test_id_map_has_a_row_for_every_input_lead():
    _, id_map = run([lead("L1", "a@x.com"), lead("L2", "a@x.com", "2026-02-01"), lead("L3", "b@x.com")])
    assert len(id_map) == 3
    assert id_map.set_index("duplicate_id")["reason"].to_dict() == {
        "L1": "kept", "L2": "duplicate_email", "L3": "kept"}


def test_real_data_merges_ten_duplicates():
    leads = clean_lead_fields(extract_all(ROOT / "data" / "raw")["leads"])
    after_quarantine, rejects = quarantine_leads(leads)
    kept, id_map = dedupe_leads(after_quarantine)
    assert len(kept) == 240
    assert len(rejects) == 9 and int((id_map["reason"] == "duplicate_email").sum()) == 10
    assert 259 == len(kept) + len(rejects) + 10
    mapping = id_map.set_index("duplicate_id")["kept_id"]
    assert mapping["L9004"] == "L0027"
    assert sorted(i for i in id_map.duplicate_id if i.startswith("L90")) == [f"L90{n:02d}" for n in range(10)]
    assert not kept["lead_id"].str.startswith("L90").any()


def test_l0027_is_unchanged_in_content_and_keeps_its_phone():
    leads = clean_lead_fields(extract_all(ROOT / "data" / "raw")["leads"])
    kept, _ = dedupe_leads(quarantine_leads(leads)[0])
    row = kept[kept["lead_id"] == "L0027"].iloc[0]
    assert row["phone_clean"] == "6795552233" and row["phone_valid"]
    assert row["created_date_clean"] == "2026-09-01"


def test_every_merged_duplicate_is_in_the_rejects_with_its_kept_id():
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
    from extract import extract_all
    from pipeline import transform
    from settings import load_settings
    s = load_settings()
    root = Path(__file__).resolve().parent.parent
    t = transform(extract_all(root / "data" / "raw"), s, s["today"])
    merged = t["rejects"][t["rejects"]["reason_code"] == "merged_duplicate"]
    assert sorted(merged["source_id"]) == [f"L900{i}" for i in range(10)]
    row = merged.set_index("source_id").loc["L9004"]
    assert "merged into L0027" in row["detail"] and row["source_table"] == "leads"
    # every raw lead is either a clean lead or a rejects row: nothing left the table without a trace
    leads_out = set(t["rejects"].loc[t["rejects"]["source_table"] == "leads", "source_id"])
    assert len(leads_out) + len(t["clean_leads"]) == 259
