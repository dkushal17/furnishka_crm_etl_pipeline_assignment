import shutil
import sqlite3
import sys
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from pipeline import run  # noqa: E402
from run_sql import run_all  # noqa: E402
from settings import load_settings  # noqa: E402

S = load_settings()


@pytest.fixture(scope="module")
def answers(tmp_path_factory):
    """Run the real pipeline in a private folder, then the five queries on its database."""
    project = tmp_path_factory.mktemp("sql")
    shutil.copytree(ROOT / "data" / "raw", project / "data" / "raw")
    assert run(S, S["today"], project)["status"] == "ok"
    conn = sqlite3.connect(project / "output" / "crm.db")
    text = (ROOT / "sql" / "analytics.sql").read_text(encoding="utf-8")
    results = {title[:2]: pd.DataFrame(rows, columns=cols) for title, cols, rows in run_all(conn, text)}
    results["conn"] = conn
    return results


def test_all_five_queries_run(answers):
    assert [k for k in answers if k != "conn"] == ["Q1", "Q2", "Q3", "Q4", "Q5"]


def test_q1_every_lead_is_in_exactly_one_stage(answers, ):
    q1 = answers["Q1"]
    assert q1["leads"].sum() == 240
    expected = pd.read_sql("SELECT stage, COUNT(*) AS n FROM lead_routing GROUP BY stage", answers["conn"]).set_index("stage")["n"]
    assert q1.set_index("stage")["leads"].to_dict() == expected.to_dict()
    assert q1["held_by_service"].sum() == 7


def test_q2_workload_adds_up_to_all_leads_and_to_the_priority_totals(answers):
    q2 = answers["Q2"]
    assert q2["total"].sum() == 240 and (q2["high"] + q2["medium"] + q2["low"] == q2["total"]).all()
    assert (q2["high"].sum(), q2["medium"].sum(), q2["low"].sum()) == (54, 40, 146)      # 2 churned customers active again are High (D25)


def test_q3_matches_a_direct_calculation(answers):
    q3 = answers["Q3"]
    direct = pd.read_sql("""SELECT r.lead_id, SUM(o.amount) AS v FROM lead_routing r JOIN clean_orders o USING (lead_id)
                            WHERE r.stage = 'Renewal Due' GROUP BY r.lead_id""", answers["conn"]).set_index("lead_id")["v"]
    assert len(q3) == 10 and q3["lifetime_value"].sum() == direct.sum() == 406000
    assert q3["lifetime_value"].is_monotonic_decreasing
    assert q3["total_in_window"].eq(406000).all()


def test_q3_a_customer_with_two_orders_is_valued_by_both(answers):
    two = pd.read_sql("SELECT lead_id, COUNT(*) n, SUM(amount) v FROM clean_orders GROUP BY lead_id HAVING n = 2", answers["conn"])
    assert len(two) == 4                                                       # L0058, L0103, L0148, L0218
    shown = answers["Q3"].query("orders == 2")
    assert (shown["lifetime_value"] > 0).all()


def test_q4_counts_every_lead_once_and_ranks_by_share(answers):
    q4 = answers["Q4"]
    assert q4["leads"].sum() == 240 and set(q4["rank"]) == set(range(1, 8))
    assert q4["share_pct"].is_monotonic_decreasing
    direct = pd.read_sql("""SELECT COUNT(*) FROM lead_routing WHERE stage IN ('SQL','Opportunity') OR is_customer = 1""",
                         answers["conn"]).iloc[0, 0]
    assert q4["sql_or_better"].sum() == direct


def test_q5_lists_exactly_the_customers_with_an_unsolved_high_ticket(answers):
    q5 = answers["Q5"]
    assert len(q5) == 7 and q5["lifetime_value"].is_monotonic_decreasing and q5["value_rank"].iloc[0] == 1
    assert (q5["team"] == "Service").all()
    assert {"L0139", "L0175", "L0123"} <= set(q5["lead_id"])
