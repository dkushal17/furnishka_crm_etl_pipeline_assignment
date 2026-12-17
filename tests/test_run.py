import json
import shutil
import sqlite3
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from logic import TEAMS  # noqa: E402
from pipeline import run  # noqa: E402
from settings import load_settings  # noqa: E402

S = load_settings()


@pytest.fixture
def project(tmp_path):
    """A private copy of the project data, so a test can damage a file safely."""
    shutil.copytree(ROOT / "data" / "raw", tmp_path / "data" / "raw")
    return tmp_path


def db(project):
    return sqlite3.connect(project / "output" / "crm.db")


def snapshot(project):
    conn = db(project)
    tables = ["lead_routing", "clean_leads", "rejects", "raw_leads"]
    counts = {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in tables}
    files = {p.name: p.read_bytes() for p in (project / "output").glob("*.csv")}
    return counts, files


def test_a_good_run_loads_everything_and_logs_it(project):
    result = run(S, S["today"], project)
    assert result["status"] == "ok"
    counts = result["counts"]
    assert counts["raw_leads"] == 259 and counts["clean_leads"] == 240 and counts["queue_rows"] == 240
    assert len(list((project / "output").glob("queue_*.csv"))) == len(TEAMS)
    assert (project / "output" / "rejects.csv").exists()
    row = db(project).execute("SELECT run_date, rule_version, status, stop_reason FROM run_log").fetchall()
    assert row == [("2026-11-16", S["rule_version"], "ok", None)]


def test_running_twice_gives_the_same_tables_and_files_but_two_log_rows(project):
    run(S, S["today"], project)
    first = snapshot(project)
    run(S, S["today"], project)
    assert snapshot(project) == first
    assert db(project).execute("SELECT COUNT(*) FROM run_log").fetchone()[0] == 2


def test_a_missing_column_stops_the_run_and_leaves_yesterdays_results(project):
    run(S, S["today"], project)
    before = snapshot(project)
    orders = project / "data" / "raw" / "orders.csv"
    orders.write_text(orders.read_text().replace("contract_end_date", "end_date", 1))
    result = run(S, S["today"], project)
    assert result["status"] == "stopped" and "contract_end_date" in result["reason"]
    assert snapshot(project) == before                                       # nothing changed
    last = db(project).execute("SELECT status, stop_reason FROM run_log ORDER BY log_id DESC").fetchone()
    assert last[0] == "stopped" and "contract_end_date" in last[1]


def test_a_truncated_file_is_a_bad_run(project):
    run(S, S["today"], project)
    before = snapshot(project)
    leads = project / "data" / "raw" / "leads.csv"
    leads.write_text("\n".join(leads.read_text().splitlines()[:13]) + "\n")      # 12 leads instead of 259
    result = run(S, S["today"], project)
    assert result["status"] == "stopped" and "leads.csv has 12 rows" in result["reason"]
    assert snapshot(project) == before                                       # the good queues are still there


def test_a_small_drop_is_only_logged_not_stopped(project):
    run(S, S["today"], project)
    leads = project / "data" / "raw" / "leads.csv"
    lines = leads.read_text().splitlines()
    leads.write_text("\n".join(lines[: int(len(lines) * 0.8)]) + "\n")           # about 20% fewer: under the 30% limit
    assert run(S, S["today"], project)["status"] == "ok"


def test_an_empty_file_stops_the_run(project):
    (project / "data" / "raw" / "tickets.csv").write_text("")
    result = run(S, S["today"], project)
    assert result["status"] == "stopped" and "tickets: file is empty" in result["reason"]
    assert not list((project / "output").glob("queue_*.csv"))                # nothing was written


def test_the_first_run_has_nothing_to_compare_with(project):
    leads = project / "data" / "raw" / "leads.csv"
    leads.write_text("\n".join(leads.read_text().splitlines()[:60]) + "\n")      # a small file on the very first run
    assert run(S, S["today"], project)["status"] == "ok"


def test_the_log_stores_row_counts_for_every_stage(project):
    run(S, S["today"], project)
    counts = json.loads(db(project).execute("SELECT counts FROM run_log").fetchone()[0])
    for key in ["raw_leads", "raw_activities", "clean_leads", "clean_activities", "rejects", "lead_routing", "queue_rows"]:
        assert key in counts


def test_a_run_writes_the_quality_report_and_logs_its_counts(project):
    result = run(S, S["today"], project)
    assert (project / "output" / "data_quality_report.md").exists()
    assert result["counts"]["dq_ticket_before_first_order"] == 23
    assert result["counts"]["dq_ambiguous_date_reads_month_day"] == 0


def test_a_rule_change_without_a_new_rule_version_stops_the_run(project):
    import copy
    assert run(S, S["today"], project)["status"] == "ok"
    changed = copy.deepcopy(S)
    changed["thresholds"]["sql_score"] = 70                                # the brief's example: SQL 60 -> 70
    before = snapshot(project)
    result = run(changed, S["today"], project)
    assert result["status"] == "stopped" and f"rule_version is still {S['rule_version']!r}" in result["reason"]
    assert snapshot(project) == before                                     # nothing was rewritten

    changed["rule_version"] = "next"                                       # the right way: a new label
    assert run(changed, S["today"], project)["status"] == "ok"
    rows = db(project).execute("SELECT rule_version, settings_hash, status FROM run_log ORDER BY log_id").fetchall()
    assert [r[2] for r in rows] == ["ok", "stopped", "ok"]
    assert rows[0][1] != rows[2][1] and rows[0][0] == S["rule_version"] and rows[2][0] == "next"


def test_the_fingerprint_ignores_settings_that_do_not_change_results():
    import copy
    from pipeline import settings_fingerprint
    other = copy.deepcopy(S)
    other["today"], other["paths"]["raw_dir"], other["bad_run"]["max_row_drop_pct"] = "2026-11-17", "x", 50
    assert settings_fingerprint(other) == settings_fingerprint(S)
    other["score"]["points"]["demo_request"] = 40
    assert settings_fingerprint(other) != settings_fingerprint(S)


def test_an_old_run_log_without_the_fingerprint_column_is_upgraded(project):
    import sqlite3 as sq
    (project / "output").mkdir()
    conn = sq.connect(project / "output" / "crm.db")
    conn.execute("CREATE TABLE run_log (log_id INTEGER PRIMARY KEY AUTOINCREMENT, run_date TEXT, rule_version TEXT, "
                 "executed_at TEXT, status TEXT, stop_reason TEXT, counts TEXT)")
    conn.commit()
    conn.close()
    assert run(S, S["today"], project)["status"] == "ok"
