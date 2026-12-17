import sys
from datetime import date
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from clean import clean_child_fields, clean_lead_fields  # noqa: E402
from extract import extract_all  # noqa: E402
from logic import build_facts, score_leads  # noqa: E402
from quality import attach_children, dedupe_leads, quarantine_leads  # noqa: E402
from settings import load_settings  # noqa: E402

S = load_settings()
TODAY = date(2026, 11, 16)


def leads_df(*rows):
    return pd.DataFrame([{"lead_id": lid, "first_name": "A", "last_name": "B", "status_clean": st,
                          "company_size_num": emp, "created_date_clean": "2026-01-01", "source": "Web", "owner": ""}
                         for lid, st, emp in rows])


def children(orders=(), tickets=(), opps=()):
    return {
        "orders": pd.DataFrame(orders, columns=["order_id", "lead_id", "order_date", "amount", "contract_end_date"]),
        "tickets": pd.DataFrame(tickets, columns=["ticket_id", "lead_id", "opened_date", "status", "severity"]),
        "opportunities": pd.DataFrame(opps, columns=["opp_id", "lead_id", "stage", "amount"]),
        "activities": pd.DataFrame(columns=["lead_id", "activity_type", "activity_date"]),
    }


def facts_for(leads, kids):
    scores = score_leads(list(leads["lead_id"]), kids["activities"], S, TODAY)
    return {f["lead_id"]: f for f in build_facts(leads, kids, scores, S, TODAY)}


def test_two_orders_use_the_first_order_and_the_latest_contract():
    kids = children(orders=[("O1", "L1", "2025-01-10", 12000.0, "2026-01-10"),
                            ("O2", "L1", "2026-01-10", 60000.0, "2027-01-10")])
    f = facts_for(leads_df(("L1", "converted", 100)), kids)["L1"]
    assert f["is_customer"] and f["first_order_date"] == "2025-01-10" and f["first_order_amount"] == 12000.0
    assert f["latest_contract_end"] == "2027-01-10" and f["latest_order_amount"] == 60000.0


def test_a_lead_without_orders_is_not_a_customer():
    f = facts_for(leads_df(("L1", "new", None)), children())["L1"]
    assert not f["is_customer"] and f["latest_contract_end"] is None and f["employees"] is None


def test_ticket_facts():
    tickets = [("T1", "L1", "2026-11-01", "Escalated", "Low"),     # serious: Escalated, even though Low
               ("T2", "L1", "2026-11-02", "Open", "Medium"),        # unsolved Medium
               ("T3", "L1", "2026-11-03", "Open", "Low"),           # unsolved Low: counts, not serious
               ("T4", "L1", "2026-11-10", "Closed", "High"),        # closed recent High: a note only
               ("T5", "L1", "2026-01-10", "Closed", "High")]        # closed but old
    f = facts_for(leads_df(("L1", "converted", 10)), children(tickets=tickets))["L1"]
    assert f["unsolved_tickets"] == 3 and f["unsolved_medium"] == 1 and f["recent_closed_serious"] == 1
    assert len(f["serious_tickets"]) == 1 and f["serious_tickets"][0].startswith("T1 (Low, Escalated")


def test_high_severity_open_ticket_is_serious_and_pending_medium_is_not():
    tickets = [("T1", "L1", "2026-11-01", "Open", "High"), ("T2", "L2", "2026-11-01", "Pending", "Medium")]
    f = facts_for(leads_df(("L1", "new", 1), ("L2", "new", 1)), children(tickets=tickets))
    assert len(f["L1"]["serious_tickets"]) == 1 and len(f["L2"]["serious_tickets"]) == 0


def test_open_opportunities_and_largest_amount():
    opps = [("P1", "L1", "Proposal", 24000.0), ("P2", "L1", "Negotiation", 80000.0), ("P3", "L1", "Closed Lost", 90000.0)]
    f = facts_for(leads_df(("L1", "qualified", 10)), children(opps=opps))["L1"]
    assert f["open_opps"] == 2 and f["largest_open_amount"] == 80000.0      # the closed deal is not counted


def test_contradictions_become_problems():
    kids = children(opps=[("P1", "L3", "Closed Won", 5000.0)])
    f = facts_for(leads_df(("L1", "converted", 5), ("L2", None, 5), ("L3", "new", 5)), kids)
    assert f["L1"]["problems"] == ["status is Converted but there is no order"]
    assert f["L2"]["problems"] == ["lead status is missing or unknown"]
    assert f["L3"]["problems"] == ["has a Closed Won opportunity but no order"]


def test_unreadable_order_date_is_a_problem_not_a_crash():
    kids = children(orders=[("O1", "L1", None, 5000.0, "2026-12-01")])
    f = facts_for(leads_df(("L1", "converted", 5)), kids)["L1"]
    assert "an order has an unreadable date" in f["problems"]


def test_real_data_facts_match_the_profile():
    raw = extract_all(ROOT / "data" / "raw")
    after_q, rej = quarantine_leads(clean_lead_fields(raw["leads"]))
    kept, id_map = dedupe_leads(after_q)
    clean, _ = attach_children(clean_child_fields(raw), id_map, rej["source_id"], TODAY)
    scores = score_leads(kept["lead_id"], clean["activities"], S, TODAY)
    facts = {f["lead_id"]: f for f in build_facts(kept, clean, scores, S, TODAY)}
    values = list(facts.values())
    assert len(values) == 240 and sum(f["is_customer"] for f in values) == 62
    assert sum(f["unsolved_tickets"] > 0 for f in values) == 17
    assert sum(len(f["serious_tickets"]) > 0 for f in values) == 7
    assert sum(f["open_opps"] > 0 for f in values) == 23
    assert sum(len(f["problems"]) > 0 for f in values) == 0                  # no contradictions in this data
    assert facts["L0138"]["latest_contract_end"] == "2026-11-24" and facts["L0138"]["unsolved_medium"] == 1
    assert facts["L0139"]["latest_contract_end"] == "2026-12-15" and len(facts["L0139"]["serious_tickets"]) == 1
