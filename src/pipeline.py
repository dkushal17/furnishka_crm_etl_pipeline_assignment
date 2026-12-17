"""The whole pipeline: extract, transform, load, then the queue files, the run log and the checks."""
import logging
from datetime import date
from pathlib import Path

import pandas as pd

from clean import clean_child_fields, clean_lead_fields
from extract import extract_all
from logic import build_facts, route_all, score_leads
from quality import attach_children, dedupe_leads, merged_rejects, quarantine_leads, reconcile

log = logging.getLogger("etl.pipeline")

ROOT = Path(__file__).resolve().parent.parent


def transform(raw, settings, today):
    """Everything between the raw files and the result tables, all in memory. Writes nothing."""
    cleaned = clean_lead_fields(raw["leads"])
    after_quarantine, lead_rejects = quarantine_leads(cleaned)
    kept, id_map = dedupe_leads(after_quarantine)
    merged = int((id_map["reason"] == "duplicate_email").sum())
    reconcile("leads (overall)", len(raw["leads"]), len(kept), len(lead_rejects), merged=merged)

    children, child_rejects = attach_children(clean_child_fields(raw), id_map, lead_rejects["source_id"], today)
    scores = score_leads(kept["lead_id"], children["activities"], settings, today)
    facts = build_facts(kept, children, scores, settings, today)
    routing = route_all(facts, settings, today)
    reconcile("leads routed", len(kept), len(routing), 0)

    # The clean table uses the cleaned values under the plain column names.
    clean_leads = kept.assign(
        email=kept["email_clean"], phone=kept["phone_clean"], company_size=kept["company_size_num"],
        country=kept["country_clean"], status=kept["status_clean"], created_date=kept["created_date_clean"])
    facts_table = pd.DataFrame(facts).assign(
        serious_tickets=lambda d: d["serious_tickets"].map("; ".join),
        problems=lambda d: d["problems"].map("; ".join))
    tables = {
        "clean_leads": clean_leads, "lead_id_map": id_map,
        "clean_activities": children["activities"], "clean_opportunities": children["opportunities"],
        "clean_orders": children["orders"], "clean_tickets": children["tickets"],
        # Quarantined leads, merged duplicates and bad child rows: every record that left, with its reason.
        "rejects": pd.concat([lead_rejects, merged_rejects(after_quarantine, id_map), child_rejects],
                             ignore_index=True),
        "customer_facts": facts_table, "lead_routing": routing,
    }
    return tables


# ---------------------------------------------------------------- run, log and bad-run checks

import argparse  # noqa: E402
import hashlib  # noqa: E402
import json  # noqa: E402
import sqlite3  # noqa: E402
import sys  # noqa: E402
from datetime import datetime  # noqa: E402

from extract import ExtractError, create_raw_tables, write_raw  # noqa: E402
from load import create_tables, write_results  # noqa: E402
from quality import ReconciliationError  # noqa: E402
from queues import build_queues, write_queues  # noqa: E402
from checks import quality_checks, write_quality_report  # noqa: E402
from settings import load_settings  # noqa: E402


class BadRunError(Exception):
    """The input looks wrong compared with the last good run. The run must stop."""


class RuleVersionError(Exception):
    """The rules changed but rule_version did not. The run must stop, or old and new results share one label."""


def create_run_log(conn):
    conn.execute("CREATE TABLE IF NOT EXISTS run_log (log_id INTEGER PRIMARY KEY AUTOINCREMENT, run_date TEXT, "
                 "rule_version TEXT, executed_at TEXT, status TEXT, stop_reason TEXT, counts TEXT, "
                 "settings_hash TEXT)")
    columns = [row[1] for row in conn.execute("PRAGMA table_info(run_log)")]
    if "settings_hash" not in columns:                # a database made before this column existed
        conn.execute("ALTER TABLE run_log ADD COLUMN settings_hash TEXT")


# Settings that do not change any result: where files live, which date is "today", the label itself,
# and the bad-run limit (it only decides whether a run is allowed, not what the run produces).
NOT_RULES = ("paths", "today", "rule_version", "bad_run")


def settings_fingerprint(settings):
    """A short hash of every rule setting (weights, thresholds, windows ...). Same rules = same hash."""
    rules = {key: value for key, value in settings.items() if key not in NOT_RULES}
    text = json.dumps(rules, sort_keys=True, default=str)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def check_rule_version(conn, version, fingerprint):
    """Stop if this rule_version was used before with DIFFERENT rules.
    Example: SQL threshold 60 -> 70 but rule_version still 'v0'. The fix is a new label such as 'v1'."""
    row = conn.execute("SELECT settings_hash FROM run_log WHERE status = 'ok' AND rule_version = ? "
                       "AND settings_hash IS NOT NULL ORDER BY log_id DESC LIMIT 1", (version,)).fetchone()
    if row is not None and row[0] != fingerprint:
        raise RuleVersionError(f"the rules in settings.toml changed but rule_version is still {version!r} "
                               f"(fingerprint was {row[0]}, now {fingerprint}): give the new rules a new label")


def check_against_last_run(conn, counts, max_drop_pct):
    """Stop if a file has far fewer rows than in the last good run. The first run has nothing to compare with."""
    row = conn.execute("SELECT counts FROM run_log WHERE status = 'ok' ORDER BY log_id DESC LIMIT 1").fetchone()
    if row is None:
        log.info("no earlier good run: row-count comparison skipped")
        return
    before = json.loads(row[0])
    for key in [k for k in counts if k.startswith("raw_")]:
        if before.get(key) and counts[key] < before[key] * (1 - max_drop_pct / 100):
            raise BadRunError(f"{key[4:]}.csv has {counts[key]} rows, last good run had {before[key]} "
                              f"(more than {max_drop_pct}% fewer)")


def _write_log(conn, run_date, rule_version, status, reason, counts, fingerprint):
    with conn:
        conn.execute("INSERT INTO run_log (run_date, rule_version, executed_at, status, stop_reason, counts, "
                     "settings_hash) VALUES (?, ?, ?, ?, ?, ?, ?)",
                     (str(run_date), rule_version, datetime.now().isoformat(timespec="seconds"),   # a label only
                      status, reason, json.dumps(counts), fingerprint))


def run(settings, today, root=ROOT):
    """Run the whole pipeline once. Returns {'status': 'ok'|'stopped', 'reason': ..., 'counts': ...}.
    A stopped run writes nothing except one run_log row; yesterday's tables and queue files stay."""
    root = Path(root)
    db_path = root / settings["paths"]["database"]
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    create_run_log(conn)
    version, counts = settings["rule_version"], {}
    fingerprint = settings_fingerprint(settings)
    try:
        check_rule_version(conn, version, fingerprint)    # first: no work is done under a wrong label
        raw = extract_all(root / settings["paths"]["raw_dir"])
        counts.update({f"raw_{name}": len(df) for name, df in raw.items()})
        log.info("extract: %s", {k: v for k, v in counts.items()})

        tables = transform(raw, settings, today)
        counts.update({f"{name}": len(df) for name, df in tables.items()})
        check_against_last_run(conn, counts, settings["bad_run"]["max_row_drop_pct"])
        quality = quality_checks(raw, tables, today)          # notes and warnings only: rows are never changed
        counts.update({f"dq_{name}": c["count"] for name, c in quality.items()})

        queues = build_queues(tables["lead_routing"], tables["clean_leads"], today)
        counts["queue_rows"] = sum(len(q) for q in queues.values())

        create_raw_tables(conn, raw)
        create_tables(conn)
        with conn:                                    # raw + clean + curated + the log row: all or nothing
            write_raw(conn, raw, today)
            write_results(conn, tables, today, version)
            conn.execute("INSERT INTO run_log (run_date, rule_version, executed_at, status, stop_reason, counts, "
                         "settings_hash) VALUES (?, ?, ?, 'ok', NULL, ?, ?)",
                         (str(today), version, datetime.now().isoformat(timespec="seconds"), json.dumps(counts),
                          fingerprint))
        write_queues(queues, tables["rejects"], root / "output")
        write_quality_report(quality, root / "output" / "data_quality_report.md", today)
        log.info("run ok: %s", counts)
        return {"status": "ok", "reason": None, "counts": counts}
    except (ExtractError, ReconciliationError, BadRunError, RuleVersionError) as err:
        log.error("run STOPPED: %s", err)
        _write_log(conn, today, version, "stopped", str(err), counts, fingerprint)
        return {"status": "stopped", "reason": str(err), "counts": counts}
    except Exception as err:                          # a bug: record it, then fail loudly
        _write_log(conn, today, version, "stopped", f"unexpected error: {err!r}", counts, fingerprint)
        raise
    finally:
        conn.close()


def main(argv=None):
    parser = argparse.ArgumentParser(description="Run the CRM lifecycle ETL once.")
    parser.add_argument("--today", help="business date, for example 2026-11-16 (default: settings.toml)")
    args = parser.parse_args(argv)
    settings = load_settings(today=args.today)
    (ROOT / "output").mkdir(exist_ok=True)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s",
                        handlers=[logging.StreamHandler(), logging.FileHandler(ROOT / "output" / "pipeline.log")])
    result = run(settings, settings["today"])
    return 0 if result["status"] == "ok" else 1


if __name__ == "__main__":
    sys.exit(main())
