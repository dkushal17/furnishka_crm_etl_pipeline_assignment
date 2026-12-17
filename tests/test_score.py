import sys
from datetime import date
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from logic import age_factor, score_leads, score_one  # noqa: E402
from settings import load_settings  # noqa: E402

S = load_settings()
TODAY = date(2026, 11, 16)


def days_ago(n):
    return (TODAY - pd.Timedelta(days=n)).isoformat()


@pytest.mark.parametrize("age, factor", [(0, 1.0), (30, 1.0), (31, 0.5), (90, 0.5), (91, 0.0), (400, 0.0)])
def test_age_weight_boundaries(age, factor):
    assert age_factor(age, S) == factor


def test_each_activity_type_uses_its_points():
    for kind, pts in {"demo_request": 30, "meeting": 20, "call": 10, "form_submit": 10}.items():
        assert score_one([(kind, days_ago(1))], S, TODAY) == pts


def test_older_activity_counts_half_then_nothing():
    assert score_one([("demo_request", days_ago(60))], S, TODAY) == 15      # half of 30
    assert score_one([("demo_request", days_ago(120))], S, TODAY) == 0


def test_web_visits_are_capped_at_ten_points():
    visits = [("web_visit", days_ago(1))] * 20                              # 20 x 2 = 40 without a cap
    assert score_one(visits, S, TODAY) == 10


def test_email_opens_are_capped_at_ten_points():
    assert score_one([("email_open", days_ago(1))] * 25, S, TODAY) == 10


def test_a_demo_is_worth_more_than_many_cheap_activities():
    cheap = [("web_visit", days_ago(1))] * 50 + [("email_open", days_ago(1))] * 50
    assert score_one(cheap, S, TODAY) == 20 < score_one([("demo_request", days_ago(1))], S, TODAY) + 0.1


def test_future_activity_is_ignored():
    assert score_one([("demo_request", (TODAY + pd.Timedelta(days=3)).isoformat())], S, TODAY) == 0


def test_no_activity_scores_zero_and_has_no_last_date():
    acts = pd.DataFrame({"lead_id": [], "activity_type": [], "activity_date": []})
    row = score_leads(["L1"], acts, S, TODAY).iloc[0]
    assert row["score"] == 0 and row["last_activity_date"] is None and not row["recent_demo"]


def test_recent_demo_and_recent_form_flags():
    acts = pd.DataFrame({"lead_id": ["L1", "L2", "L3"], "activity_type": ["demo_request", "form_submit", "demo_request"],
                         "activity_date": [days_ago(29), days_ago(10), days_ago(31)]})
    rows = score_leads(["L1", "L2", "L3"], acts, S, TODAY).set_index("lead_id")
    assert rows.loc["L1", "recent_demo"] and rows.loc["L1", "recent_demo_or_form"]
    assert not rows.loc["L2", "recent_demo"] and rows.loc["L2", "recent_demo_or_form"]   # a form is not a demo
    assert not rows.loc["L3", "recent_demo"]                                             # 31 days is not recent
