import sys
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from clean import clean_child_fields, clean_lead_fields  # noqa: E402
from extract import extract_all  # noqa: E402
from logic import build_facts, decide, onboarding_days, renewal_window_days, score_leads  # noqa: E402
from quality import attach_children, dedupe_leads, quarantine_leads  # noqa: E402
from settings import load_settings  # noqa: E402

S = load_settings()
TODAY = date(2026, 11, 16)


def d(offset):
    """The date `offset` days from today, as text."""
    return (TODAY + timedelta(days=offset)).isoformat()


def lead(**kw):
    """A non-customer with nothing special. Change only what a test cares about."""
    base = {"lead_id": "L1", "name": "A B", "status": "new", "employees": 50, "created_date": d(-30), "score": 0.0,
            "last_activity_date": d(-5), "recent_demo": False, "recent_demo_or_form": False,
            "is_customer": False, "first_order_date": None, "first_order_amount": None,
            "latest_contract_end": None, "latest_order_amount": None, "unsolved_tickets": 0,
            "serious_tickets": [], "unsolved_medium": 0, "recent_closed_serious": 0, "open_opps": 0,
            "largest_open_amount": None, "won_opps": 0, "problems": [], "lifetime_value": None, "recent_signal": None}
    return {**base, **kw}


def customer(**kw):
    """A customer whose contract ends in 200 days and who bought long ago: Active Customer."""
    base = {"status": "converted", "is_customer": True, "first_order_date": d(-165), "first_order_amount": 12000.0,
            "latest_contract_end": d(200), "latest_order_amount": 12000.0, "lifetime_value": 12000.0}
    return lead(**{**base, **kw})                      # the test's own values win


def route(f):
    r = decide(f, S, TODAY)
    return r["stage"], r["team"]


# ---- one test per row of the routing table -----------------------------------------------------------
def test_row1_serious_ticket_goes_to_service_but_keeps_its_stage():
    r = decide(customer(serious_tickets=["T1 (High, Open)"]), S, TODAY)
    assert (r["stage"], r["team"], r["rule"]) == ("Active Customer", "Service", 1)


def test_row2_renewal_due_inside_the_window():
    # 12,000 contract -> 30-day window. Ends in 30 days: due. In 31 days: not yet.
    assert route(customer(latest_contract_end=d(30))) == ("Renewal Due", "Renewals")
    assert route(customer(latest_contract_end=d(31))) == ("Active Customer", "Account Management")


def test_row2_window_depends_on_contract_size():
    assert renewal_window_days(60000.0, S) == 90 and renewal_window_days(59999.0, S) == 60
    assert renewal_window_days(24000.0, S) == 60 and renewal_window_days(23999.0, S) == 30
    assert route(customer(latest_contract_end=d(90), latest_order_amount=60000.0)) == ("Renewal Due", "Renewals")


def test_row2_contract_ending_today_is_still_running():
    assert route(customer(latest_contract_end=d(0))) == ("Renewal Due", "Renewals")


def test_row3_renewal_overdue_up_to_the_grace_period():
    assert route(customer(latest_contract_end=d(-1))) == ("Renewal Overdue", "Renewals")
    assert route(customer(latest_contract_end=d(-60))) == ("Renewal Overdue", "Renewals")   # exactly 60 days ago


def test_row4_churned_after_the_grace_period():
    assert route(customer(latest_contract_end=d(-61))) == ("Churned", "Win-back")


def test_row5_onboarding_depends_on_company_size():
    assert onboarding_days(lead(employees=99), S) == 30 and onboarding_days(lead(employees=100), S) == 45
    assert onboarding_days(lead(employees=499), S) == 45 and onboarding_days(lead(employees=500), S) == 60
    young = customer(first_order_date=d(-40), employees=100)          # 45 days allowed
    assert route(young) == ("Onboarding", "Customer Success (Onboarding)")
    assert route(customer(first_order_date=d(-46), employees=100)) == ("Active Customer", "Account Management")


def test_row5_onboarding_uses_order_amount_only_if_employees_are_blank():
    assert onboarding_days(lead(employees=None, first_order_amount=60000.0), S) == 60
    assert onboarding_days(lead(employees=None, first_order_amount=24000.0), S) == 45
    assert onboarding_days(lead(employees=None, first_order_amount=5000.0), S) == 30
    assert onboarding_days(lead(employees=10, first_order_amount=90000.0), S) == 30   # employees win


def test_row6_any_other_customer_is_active():
    assert route(customer()) == ("Active Customer", "Account Management")


def test_row7_disqualified_goes_to_no_action_even_with_a_high_score():
    assert route(lead(status="disqualified", score=90.0, recent_demo=True)) == ("Disqualified", "No Action")


def test_row8_open_opportunity_goes_to_sales_split_by_size():
    assert route(lead(open_opps=1)) == ("Opportunity", "Inside Sales")
    assert route(lead(open_opps=1, employees=500)) == ("Opportunity", "Enterprise Sales")
    assert route(lead(open_opps=2, largest_open_amount=60000.0)) == ("Opportunity", "Enterprise Sales")
    assert route(lead(open_opps=2, largest_open_amount=59999.0)) == ("Opportunity", "Inside Sales")


def test_row9_lost_without_new_interest_goes_to_nurture():
    assert route(lead(status="lost")) == ("Lost", "Marketing Nurture")


def test_row9_lost_who_asks_for_a_demo_again_falls_through_to_sql():
    assert route(lead(status="lost", recent_demo=True, recent_demo_or_form=True)) == ("SQL", "Inside Sales")


def test_row10_sql_by_recent_demo_score_or_qualified_status():
    assert route(lead(recent_demo=True)) == ("SQL", "Inside Sales")
    assert route(lead(score=60.0)) == ("SQL", "Inside Sales")
    assert route(lead(score=59.5)) == ("MQL", "Marketing Nurture")
    assert route(lead(status="qualified")) == ("SQL", "Inside Sales")


def test_row11_dormant_needs_both_quiet_for_90_days_and_created_over_90_days_ago():
    quiet_and_old = lead(last_activity_date=d(-91), created_date=d(-200))
    assert route(quiet_and_old) == ("Dormant", "Reactivation")
    assert route(lead(last_activity_date=d(-90), created_date=d(-200))) == ("Subscriber", "Marketing Nurture")
    assert route(lead(last_activity_date=d(-91), created_date=d(-80))) == ("Subscriber", "Marketing Nurture")
    assert route(lead(last_activity_date=None, created_date=d(-80))) == ("Subscriber", "Marketing Nurture")  # new, no activity yet
    assert route(lead(last_activity_date=None, created_date=d(-200))) == ("Dormant", "Reactivation")


def test_row12_mql_by_score_30_to_59():
    assert route(lead(score=30.0)) == ("MQL", "Marketing Nurture")


def test_row13_everyone_else_is_a_subscriber():
    assert route(lead(score=29.5)) == ("Subscriber", "Marketing Nurture")


def test_needs_review_for_contradictory_data_beats_every_other_rule():
    f = lead(status="converted", problems=["status is Converted but there is no order"],
             serious_tickets=["T1 (High, Open)"], score=99.0)
    assert route(f) == ("Needs Review", "Needs Review")


# ---- precedence --------------------------------------------------------------------------------------
def test_ticket_beats_renewal_L0139_style():
    # High escalated ticket and a renewal 29 days away (60,000 -> 90-day window): Service owns it.
    f = customer(latest_contract_end=d(29), latest_order_amount=60000.0, serious_tickets=["T53 (High, Escalated)"])
    r = decide(f, S, TODAY)
    assert (r["stage"], r["team"], r["would_be_team"]) == ("Renewal Due", "Service", "Renewals")


def test_medium_pending_ticket_does_not_block_a_renewal_L0138_style():
    f = customer(latest_contract_end=d(8), unsolved_tickets=1, unsolved_medium=1)
    assert route(f) == ("Renewal Due", "Renewals")


def test_escalated_low_ticket_goes_to_service():
    assert decide(customer(serious_tickets=["T9 (Low, Escalated)"]), S, TODAY)["team"] == "Service"


def test_customer_with_a_recent_demo_stays_with_the_customer_team():
    assert route(customer(recent_demo=True)) == ("Active Customer", "Account Management")


def test_customer_status_and_score_do_not_matter():
    assert route(customer(status="qualified", score=99.0)) == ("Active Customer", "Account Management")


# ---- the real data -----------------------------------------------------------------------------------
def real_decisions():
    raw = extract_all(ROOT / "data" / "raw")
    after_q, rej = quarantine_leads(clean_lead_fields(raw["leads"]))
    kept, id_map = dedupe_leads(after_q)
    clean, _ = attach_children(clean_child_fields(raw), id_map, rej["source_id"], TODAY)
    scores = score_leads(kept["lead_id"], clean["activities"], S, TODAY)
    facts = build_facts(kept, clean, scores, S, TODAY)
    return {f["lead_id"]: (f, decide(f, S, TODAY)) for f in facts}


def test_real_data_precedence_examples():
    out = real_decisions()
    f139, r139 = out["L0139"]
    assert (r139["team"], r139["stage"]) == ("Service", "Renewal Due")
    f138, r138 = out["L0138"]
    assert (r138["team"], r138["stage"]) == ("Renewals", "Renewal Due")


def test_real_data_every_lead_gets_exactly_one_stage_and_team():
    out = real_decisions()
    assert len(out) == 240
    assert all(r["team"] in __import__("logic").TEAMS for _, r in out.values())


def test_real_data_customer_stages_match_the_profile():
    out = real_decisions()
    stages = pd.Series([r["stage"] for f, r in out.values() if f["is_customer"]]).value_counts().to_dict()
    assert stages["Churned"] == 14 and stages["Renewal Overdue"] == 4                  # profile: 14 churned, 4 overdue (60 days)
    assert sum(stages.values()) == 62


def test_row4_win_back_lasts_365_days_after_the_contract_ended():
    assert route(customer(latest_contract_end=d(-365))) == ("Churned", "Win-back")          # last day included
    assert route(customer(latest_contract_end=d(-366))) == ("Churned", "Marketing Nurture")
    # active again: Win-back takes the call however long ago they left
    assert route(customer(latest_contract_end=d(-700), recent_signal="meeting on 2026-11-10")) == ("Churned", "Win-back")


def test_win_back_limit_moves_nobody_in_this_data():
    teams = {dec["team"] for f, dec in real_decisions().values() if dec["base_stage"] == "Churned"}
    assert "Marketing Nurture" not in teams                 # the oldest churn is L0116, 290 days ago
