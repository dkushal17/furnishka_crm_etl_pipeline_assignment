import sqlite3
import sys
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from extract import extract_all  # noqa: E402
from load import load_results  # noqa: E402
from pipeline import transform  # noqa: E402
from settings import load_settings  # noqa: E402

S = load_settings()
TODAY = S["today"]


@pytest.fixture(scope="module")
def tables():
    return transform(extract_all(ROOT / "data" / "raw"), S, TODAY)


def count(conn, table, run_date=None):
    sql = f"SELECT COUNT(*) FROM {table}" + (" WHERE run_date = ?" if run_date else "")
    return conn.execute(sql, (run_date,) if run_date else ()).fetchone()[0]


def test_every_table_has_the_expected_row_count(tables):
    sizes = {name: len(df) for name, df in tables.items()}
    assert sizes == {"clean_leads": 240, "lead_id_map": 250, "clean_activities": 942, "clean_opportunities": 99,
                     "clean_orders": 66, "clean_tickets": 81, "rejects": 9 + 10 + 21 + 2 + 1, "customer_facts": 240,
                     "lead_routing": 240}


def test_loading_twice_for_the_same_date_gives_the_same_counts(tables):
    conn = sqlite3.connect(":memory:")
    load_results(conn, tables, "2026-11-16", "v0")
    first = {name: count(conn, name) for name in tables}
    load_results(conn, tables, "2026-11-16", "v0")
    assert {name: count(conn, name) for name in tables} == first
    assert first["lead_routing"] == 240


def test_a_new_date_is_added_and_the_old_date_keeps_its_rule_version(tables):
    conn = sqlite3.connect(":memory:")
    load_results(conn, tables, "2026-11-16", "v0")
    load_results(conn, tables, "2026-11-17", "v1")
    assert count(conn, "lead_routing") == 480
    versions = dict(conn.execute("SELECT run_date, rule_version FROM lead_routing GROUP BY run_date").fetchall())
    assert versions == {"2026-11-16": "v0", "2026-11-17": "v1"}          # history is not rewritten


def test_a_failure_in_one_table_changes_nothing(tables):
    conn = sqlite3.connect(":memory:")
    load_results(conn, tables, "2026-11-16", "v0")
    before = {name: count(conn, name) for name in tables}
    broken = dict(tables)
    broken["lead_routing"] = pd.concat([tables["lead_routing"], tables["lead_routing"].head(1)])   # same key twice
    with pytest.raises(sqlite3.IntegrityError):
        load_results(conn, broken, "2026-11-16", "v0")
    assert {name: count(conn, name) for name in tables} == before        # rolled back, including earlier tables


def test_missing_column_stops_the_load_with_a_clear_message(tables):
    conn = sqlite3.connect(":memory:")
    broken = dict(tables)
    broken["lead_routing"] = tables["lead_routing"].drop(columns=["priority"])
    with pytest.raises(ValueError, match="priority"):
        load_results(conn, broken, "2026-11-16", "v0")


def test_values_survive_the_round_trip(tables):
    conn = sqlite3.connect(":memory:")
    load_results(conn, tables, "2026-11-16", "v0")
    row = conn.execute("SELECT team, stage, priority, renewal_due FROM lead_routing WHERE lead_id = 'L0139'").fetchone()
    assert row == ("Service", "Renewal Due", "High", "2026-12-15")
    assert conn.execute("SELECT kept_id FROM lead_id_map WHERE duplicate_id = 'L9004'").fetchone()[0] == "L0027"
    assert conn.execute("SELECT COUNT(*) FROM clean_activities WHERE lead_id = 'L0027'").fetchone()[0] == 2


def test_an_older_database_gets_the_new_columns(tables):
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE lead_routing (run_date TEXT, rule_version TEXT, lead_id TEXT, name TEXT, stage TEXT, "
                 "team TEXT, priority TEXT, reason TEXT, score REAL, rule INTEGER, is_customer INTEGER, "
                 "renewal_due TEXT, contract_end TEXT, owner TEXT, PRIMARY KEY (run_date, lead_id))")
    load_results(conn, tables, "2026-11-16", "v1")
    assert count(conn, "lead_routing", "2026-11-16") == 240
    assert conn.execute("SELECT lifetime_value FROM lead_routing WHERE lead_id = 'L0130'").fetchone()[0] == 120000
