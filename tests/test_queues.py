import sys
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from extract import extract_all  # noqa: E402
from logic import TEAMS  # noqa: E402
from pipeline import transform  # noqa: E402
from quality import ReconciliationError  # noqa: E402
from queues import QUEUE_COLUMNS, build_queues, team_slug, write_queues  # noqa: E402
from settings import load_settings  # noqa: E402

S = load_settings()


@pytest.fixture(scope="module")
def tables():
    return transform(extract_all(ROOT / "data" / "raw"), S, S["today"])


def routing_row(lead_id, team, priority, score=0.0, renewal_due=None, lifetime_value=None):
    return {"lead_id": lead_id, "name": "N", "stage": "SQL", "team": team, "priority": priority, "reason": "r",
            "score": score, "rule": 10, "is_customer": False, "renewal_due": renewal_due, "contract_end": renewal_due,
            "owner": None, "lifetime_value": lifetime_value}


def contacts(*ids):
    return pd.DataFrame({"lead_id": list(ids), "company": "C", "email": "a@b.com", "phone": "1", "phone_valid": True})


def test_file_names():
    assert team_slug("Win-back") == "win_back" and team_slug("Account Management") == "account_management"
    assert team_slug("Needs Review") == "needs_review"


def test_every_team_has_a_queue_even_when_empty():
    queues = build_queues(pd.DataFrame([routing_row("L1", "Inside Sales", "High")]), contacts("L1"), "2026-11-16")
    assert list(queues) == TEAMS and len(queues["Service"]) == 0 and len(queues["Inside Sales"]) == 1


def test_sorted_by_priority_then_nearest_deadline_then_highest_score():
    routing = pd.DataFrame([
        routing_row("L1", "Renewals", "Medium", 5.0, "2026-12-01"),
        routing_row("L2", "Renewals", "High", 1.0, "2026-12-20"),
        routing_row("L3", "Renewals", "High", 1.0, "2026-11-20"),
        routing_row("L4", "Renewals", "High", 9.0, "2026-11-20"),
        routing_row("L5", "Renewals", "Low", 50.0, None)])
    ids = build_queues(routing, contacts("L1", "L2", "L3", "L4", "L5"), "2026-11-16")["Renewals"]["lead_id"].tolist()
    assert ids == ["L4", "L3", "L2", "L1", "L5"]       # High first; same deadline -> higher score; Low without a date last


def test_a_lead_missing_from_the_queues_stops_the_run():
    routing = pd.DataFrame([routing_row("L1", "Inside Sales", "High")])
    with pytest.raises(ReconciliationError):
        build_queues(routing, contacts("L1", "L2"), "2026-11-16")          # two clean leads, one routed


def test_real_data_every_lead_is_in_exactly_one_queue(tables):
    queues = build_queues(tables["lead_routing"], tables["clean_leads"], "2026-11-16")
    assert sum(len(q) for q in queues.values()) == 240
    all_ids = pd.concat([q["lead_id"] for q in queues.values()])
    assert all_ids.is_unique
    assert len(queues["Needs Review"]) == 0 and len(queues["Service"]) == 7
    assert queues["Service"]["priority"].eq("High").all()
    assert list(queues["Service"].columns) == QUEUE_COLUMNS


def test_service_queue_is_sorted_by_deadline_and_shows_it(tables):
    service = build_queues(tables["lead_routing"], tables["clean_leads"], "2026-11-16")["Service"]
    dated = service["renewal_due"].dropna().tolist()
    assert dated == sorted(dated) and "2026-12-15" in dated               # L0139's deadline is visible to Service


def test_files_are_written_for_every_team_and_rerun_gives_identical_files(tables, tmp_path):
    queues = build_queues(tables["lead_routing"], tables["clean_leads"], "2026-11-16")
    written = write_queues(queues, tables["rejects"], tmp_path)
    assert len(written) == len(TEAMS) + 1 and written["queue_needs_review.csv"] == 0 and written["rejects.csv"] == 43
    first = {p.name: p.read_bytes() for p in tmp_path.iterdir()}
    write_queues(queues, tables["rejects"], tmp_path)
    assert {p.name: p.read_bytes() for p in tmp_path.iterdir()} == first   # byte-for-byte the same
    assert not list(tmp_path.glob("*.tmp"))                                # no temporary files left behind
    empty = (tmp_path / "queue_needs_review.csv").read_text().strip()
    assert empty == ",".join(QUEUE_COLUMNS)                                # an empty queue still has its header


def test_an_invalid_phone_is_blank_in_the_queue():
    leads = pd.DataFrame({"lead_id": ["L1", "L2"], "company": "C", "email": "a@b.com",
                          "phone": ["12345", "9198000000"], "phone_valid": [False, True]})
    rows = [routing_row("L1", "Inside Sales", "High"), routing_row("L2", "Inside Sales", "Low")]
    q = build_queues(pd.DataFrame(rows), leads, "2026-11-16")["Inside Sales"].set_index("lead_id")
    assert pd.isna(q.loc["L1", "phone"]) and q.loc["L2", "phone"] == "9198000000"


def test_no_real_queue_shows_an_invalid_phone(tables):
    for team, q in build_queues(tables["lead_routing"], tables["clean_leads"], "2026-11-16").items():
        phones = q["phone"].dropna()
        assert not (phones == "12345").any() and (phones.str.len() >= 10).all(), team


def test_a_stale_queue_file_from_an_old_team_name_is_removed(tables, tmp_path):
    (tmp_path / "queue_onboarding.csv").write_text("old")
    (tmp_path / "notes.txt").write_text("keep me")                         # not a queue file: untouched
    write_queues(build_queues(tables["lead_routing"], tables["clean_leads"], "2026-11-16"), tables["rejects"], tmp_path)
    assert not (tmp_path / "queue_onboarding.csv").exists()
    assert (tmp_path / "queue_customer_success_onboarding.csv").exists() and (tmp_path / "notes.txt").exists()


def test_win_back_is_sorted_by_lifetime_value_inside_each_priority():
    rows = [routing_row("L1", "Win-back", "Medium", score=40, lifetime_value=5000.0),
            routing_row("L2", "Win-back", "Medium", score=1, lifetime_value=120000.0),
            routing_row("L3", "Win-back", "High", score=0, lifetime_value=5000.0)]
    q = build_queues(pd.DataFrame(rows), contacts("L1", "L2", "L3"), "2026-11-16")["Win-back"]
    assert q["lead_id"].tolist() == ["L3", "L2", "L1"]          # High first, then 120,000 before 5,000


def test_real_win_back_queue_starts_with_the_two_active_again_then_the_biggest(tables):
    q = build_queues(tables["lead_routing"], tables["clean_leads"], "2026-11-16")["Win-back"]
    assert q["lead_id"].tolist()[:2] == ["L0073", "L0187"] and set(q["priority"][:2]) == {"High"}
    medium = q[q["priority"] == "Medium"]
    assert medium["lifetime_value"].tolist() == sorted(medium["lifetime_value"], reverse=True)
    assert medium["lifetime_value"].iloc[0] == 120000
