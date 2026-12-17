import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from clean import (clean_company_size, clean_country, clean_email, clean_lead_fields,  # noqa: E402
                   clean_phone, clean_status)
from extract import extract_all  # noqa: E402


@pytest.mark.parametrize("text, expected", [
    ("  Lucas.Nguyen@Mail.COM ", ("lucas.nguyen@mail.com", True)),   # trim + lower-case
    ("", (None, False)),
    ("   ", (None, False)),
    ("john.doe@@mail.com", ("john.doe@@mail.com", False)),           # two @
    ("no-at-sign.com", ("no-at-sign.com", False)),
    ("a@b", ("a@b", False)),                                         # no dot in the domain
    ("x y@z.com", ("x y@z.com", False)),                             # a space
])
def test_email(text, expected):
    assert clean_email(text) == expected


@pytest.mark.parametrize("text, expected", [
    ("(885) 555-6147", ("8855556147", True)),      # 10 digits
    ("+91 9877834855", ("919877834855", True)),    # 12 digits
    ("12345", ("12345", False)),                    # too short, flagged not rejected
    ("", (None, False)),
])
def test_phone(text, expected):
    assert clean_phone(text) == expected


@pytest.mark.parametrize("text, expected", [
    ("USA", "United States"), ("US", "United States"), ("United States", "United States"),
    ("UK", "United Kingdom"), ("india", "India"), ("IN", "India"), ("UAE", "United Arab Emirates"),
    ("Germany", "Germany"), ("  india ", "India"), ("", None), ("Atlantis", "Atlantis"),
])
def test_country(text, expected):
    assert clean_country(text) == expected


@pytest.mark.parametrize("text, expected", [
    ("NEW", "new"), ("Converted", "converted"), ("qualified", "qualified"), (" WORKING ", "working"),
    ("DISQUALIFIED", "disqualified"), ("Lost", "lost"), ("", None), ("maybe", None),
])
def test_status(text, expected):
    assert clean_status(text) == expected


def test_company_size():
    assert clean_company_size("250") == 250
    assert clean_company_size("") is None
    assert clean_company_size("many") is None


def test_bad_phone_alone_does_not_remove_a_row():
    # A lead with a good email and a bad phone must stay. Cleaning only adds flags.
    leads = extract_all(ROOT / "data" / "raw")["leads"]
    cleaned = clean_lead_fields(leads)
    assert len(cleaned) == len(leads) == 259
    row = cleaned[cleaned.email_valid & ~cleaned.phone_valid].iloc[0]
    assert row["phone_clean"] != "" and row["email_valid"]


def test_real_leads_match_the_profile():
    cleaned = clean_lead_fields(extract_all(ROOT / "data" / "raw")["leads"])
    assert cleaned.status_clean.value_counts().to_dict() == {
        "new": 101, "converted": 64, "qualified": 49, "working": 25, "disqualified": 12, "lost": 8}
    assert cleaned.country_clean.value_counts().to_dict() == {
        "India": 85, "United States": 78, "United Kingdom": 51, "Germany": 20, "United Arab Emirates": 20}
    assert cleaned.country_clean.isna().sum() == 5
    assert (int(cleaned.email_valid.sum()), int(cleaned.email_clean.isna().sum())) == (250, 5)
    assert (int(cleaned.phone_valid.sum()), int(cleaned.phone_clean.isna().sum())) == (111, 82)
    assert int(cleaned.company_size_num.isna().sum()) == 18
