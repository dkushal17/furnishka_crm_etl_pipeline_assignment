import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))
from logic import PRIORITY_RANK, decide, priority_of, reason_of, route_all  # noqa: E402
from test_routing import S, TODAY, customer, d, lead, real_decisions  # noqa: E402


def prio(f):
    return priority_of(f, decide(f, S, TODAY), S)


def test_service_and_overdue_renewals_are_high():
    assert prio(customer(serious_tickets=["T1 (High, Open)"])) == "High"
    assert prio(customer(latest_contract_end=d(-10))) == "High"


def test_renewal_is_high_within_14_days_or_with_an_unsolved_medium_ticket_else_medium():
    assert prio(customer(latest_contract_end=d(14))) == "High"
    assert prio(customer(latest_contract_end=d(15))) == "Medium"
    assert prio(customer(latest_contract_end=d(25), unsolved_medium=1)) == "High"           # L0138 style
    assert prio(customer(latest_contract_end=d(25), unsolved_tickets=1)) == "Medium"        # a Low ticket does not raise it


def test_recent_demo_makes_sql_and_opportunity_high():
    assert prio(lead(recent_demo=True)) == "High"
    assert prio(lead(open_opps=1, recent_demo=True)) == "High"
    assert prio(lead(status="qualified")) == "Medium"


def test_medium_stages():
    assert prio(customer(first_order_date=d(-5))) == "Medium"                                # onboarding
    assert prio(lead(open_opps=1)) == "Medium"
    assert prio(customer(latest_contract_end=d(-100))) == "Medium"                           # churned, win-back
    assert prio(lead(problems=["x"])) == "Medium"                                            # needs review


def test_everyone_else_is_low():
    assert prio(customer()) == "Low"                                                         # active customer
    assert prio(lead()) == "Low" and prio(lead(score=40.0)) == "Low"
    assert prio(lead(status="disqualified")) == "Low" and prio(lead(status="lost")) == "Low"


def test_reason_for_a_renewal_carries_the_real_numbers():
    f = customer(latest_contract_end=d(8), latest_order_amount=12000.0, unsolved_tickets=1, unsolved_medium=1)
    text = reason_of(f, decide(f, S, TODAY), S)
    assert "8 days" in text and "window is 30 days" in text and "12,000" in text and "Medium ticket raises the priority" in text


def test_reason_for_service_explains_ticket_stage_and_where_it_goes_next():
    f = customer(latest_contract_end=d(29), latest_order_amount=60000.0, serious_tickets=["T53 (High, Escalated, opened 2026-11-11)"])
    text = reason_of(f, decide(f, S, TODAY), S)
    assert "T53" in text and "Renewal Due" in text and "29 days" in text and "goes to Renewals" in text


def test_reason_for_sql_lists_every_cause():
    f = lead(recent_demo=True, score=65.0, status="qualified")
    text = reason_of(f, decide(f, S, TODAY), S)
    assert "demo request" in text and "score 65" in text and "Qualified" in text


def test_reason_for_needs_review_names_the_problem():
    f = lead(status="converted", problems=["status is Converted but there is no order"])
    assert reason_of(f, decide(f, S, TODAY), S) == "Needs review: status is Converted but there is no order."


def test_every_real_lead_has_a_reason_and_a_valid_priority():
    out = real_decisions()
    table = route_all([f for f, _ in out.values()], S, TODAY)
    assert len(table) == 240 and table["lead_id"].is_unique
    assert (table["reason"].str.len() > 10).all()
    assert set(table["priority"]) <= set(PRIORITY_RANK)
    assert table[table.team == "Service"]["priority"].eq("High").all()


def test_service_rows_carry_the_renewal_deadline():
    out = real_decisions()
    table = route_all([f for f, _ in out.values()], S, TODAY).set_index("lead_id")
    assert table.loc["L0139", "renewal_due"] == "2026-12-15"
    assert table.loc["L0138", "priority"] == "High" and table.loc["L0138", "team"] == "Renewals"


def test_churned_customer_with_a_strong_signal_is_high_else_medium():
    churned = dict(latest_contract_end=d(-100))
    assert prio(customer(**churned)) == "Medium"
    assert prio(customer(**churned, recent_signal="meeting on 2026-11-06")) == "High"
    # the signal only matters for churned customers: an active customer stays Low
    assert prio(customer(recent_signal="call on 2026-11-10")) == "Low"


def test_reason_for_win_back_names_the_signal_and_the_value():
    f = customer(latest_contract_end=d(-100), recent_signal="meeting on 2026-11-06", lifetime_value=120000.0)
    text = reason_of(f, decide(f, S, TODAY), S)
    assert "Active again: meeting on 2026-11-06 (last 30 days)" in text and "Lifetime value 120,000" in text


def test_real_data_two_churned_customers_are_active_again():
    out = real_decisions()
    high = sorted(lid for lid, (f, dec) in out.items()
                  if dec["team"] == "Win-back" and priority_of(f, dec, S) == "High")
    assert high == ["L0073", "L0187"]                      # a meeting and a call; email opens do not count
    assert out["L0073"][0]["recent_signal"] == "meeting on 2026-11-06"
    assert out["L0130"][0]["recent_signal"] is None and out["L0130"][0]["lifetime_value"] == 120000


def test_past_the_win_back_period_is_low_and_says_why():
    f = customer(latest_contract_end=d(-400))
    dec = decide(f, S, TODAY)
    assert dec["team"] == "Marketing Nurture" and priority_of(f, dec, S) == "Low"
    assert "Past the 365-day Win-back period: Marketing Nurture keeps in touch by email." in reason_of(f, dec, S)
    g = customer(latest_contract_end=d(-400), recent_signal="call on 2026-11-12")
    assert priority_of(g, decide(g, S, TODAY), S) == "High"


def test_a_long_churned_customer_with_a_serious_ticket_still_goes_to_service():
    f = customer(latest_contract_end=d(-400), serious_tickets=["T1 (High, Open, opened 2026-11-10)"])
    dec = decide(f, S, TODAY)
    assert dec["team"] == "Service" and dec["would_be_team"] == "Marketing Nurture"
