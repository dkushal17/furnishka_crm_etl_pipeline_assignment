"""Save the clean and curated tables. Safe to run twice (idempotent)."""
import logging

import pandas as pd

log = logging.getLogger("etl.load")

# name -> (columns, primary key). Every table also gets run_date and rule_version first.
SCHEMAS = {
    "clean_leads": (["lead_id TEXT", "first_name TEXT", "last_name TEXT", "email TEXT", "email_valid INTEGER",
                     "phone TEXT", "phone_valid INTEGER", "company TEXT", "company_size INTEGER", "industry TEXT",
                     "country TEXT", "source TEXT", "status TEXT", "created_date TEXT",
                     "created_date_ambiguous INTEGER", "owner TEXT", "source_row INTEGER"], ["lead_id"]),
    "lead_id_map": (["duplicate_id TEXT", "kept_id TEXT", "reason TEXT"], ["duplicate_id"]),
    "clean_activities": (["activity_id TEXT", "lead_id TEXT", "source_lead_id TEXT", "activity_type TEXT",
                          "activity_date TEXT", "source_row INTEGER"], ["activity_id"]),
    "clean_opportunities": (["opp_id TEXT", "lead_id TEXT", "source_lead_id TEXT", "stage TEXT", "amount REAL",
                             "close_date TEXT", "source_row INTEGER"], ["opp_id"]),
    "clean_orders": (["order_id TEXT", "lead_id TEXT", "source_lead_id TEXT", "order_date TEXT", "amount REAL",
                      "contract_end_date TEXT", "source_row INTEGER"], ["order_id"]),
    "clean_tickets": (["ticket_id TEXT", "lead_id TEXT", "source_lead_id TEXT", "opened_date TEXT", "status TEXT",
                       "severity TEXT", "source_row INTEGER"], ["ticket_id"]),
    "rejects": (["source_table TEXT", "source_row INTEGER", "source_id TEXT", "reason_code TEXT", "detail TEXT"],
                ["source_table", "source_row"]),
    "customer_facts": (["lead_id TEXT", "status TEXT", "employees INTEGER", "is_customer INTEGER",
                        "first_order_date TEXT", "first_order_amount REAL", "latest_contract_end TEXT",
                        "latest_order_amount REAL", "unsolved_tickets INTEGER", "serious_tickets TEXT",
                        "unsolved_medium INTEGER", "recent_closed_serious INTEGER", "open_opps INTEGER",
                        "largest_open_amount REAL", "won_opps INTEGER", "score REAL", "activity_count INTEGER",
                        "last_activity_date TEXT", "recent_demo INTEGER", "recent_demo_or_form INTEGER",
                        "problems TEXT", "lifetime_value REAL", "recent_signal TEXT"], ["lead_id"]),
    "lead_routing": (["lead_id TEXT", "name TEXT", "stage TEXT", "team TEXT", "priority TEXT", "reason TEXT",
                      "score REAL", "rule INTEGER", "is_customer INTEGER", "renewal_due TEXT",
                      "contract_end TEXT", "owner TEXT", "lifetime_value REAL"], ["lead_id"]),
}


def create_tables(conn):
    for name, (cols, pk) in SCHEMAS.items():
        key = ", ".join(["run_date"] + pk)
        conn.execute(f"CREATE TABLE IF NOT EXISTS {name} (run_date TEXT, rule_version TEXT, "
                     f"{', '.join(cols)}, PRIMARY KEY ({key}))")
        # A database made before a column was added gets the column; old rows hold NULL there.
        have = {row[1] for row in conn.execute(f"PRAGMA table_info({name})")}
        for col in cols:
            if col.split()[0] not in have:
                conn.execute(f"ALTER TABLE {name} ADD COLUMN {col}")


def _python_value(value):
    """SQLite accepts plain Python values only: NaN becomes NULL, numpy numbers and booleans become Python ones."""
    if value is None or (not isinstance(value, str) and pd.isna(value)):
        return None
    if isinstance(value, bool):
        return int(value)
    return value.item() if hasattr(value, "item") else value


def write_results(conn, tables, run_date, rule_version):
    """Replace this run_date's rows in every table. No commit here: the caller owns the transaction."""
    for name, df in tables.items():
        names = [c.split()[0] for c in SCHEMAS[name][0]]
        missing = [c for c in names if c not in df.columns]
        if missing:
            raise ValueError(f"{name}: missing column(s) {missing}")
        marks = ", ".join("?" * (len(names) + 2))
        conn.execute(f"DELETE FROM {name} WHERE run_date = ?", (str(run_date),))
        rows = [(str(run_date), rule_version, *map(_python_value, r))
                for r in df[names].itertuples(index=False, name=None)]
        conn.executemany(f"INSERT INTO {name} VALUES ({marks})", rows)
        log.info("%s: %d rows for %s (rule_version %s)", name, len(rows), run_date, rule_version)


def load_results(conn, tables, run_date, rule_version):
    """Stand-alone load: all tables in ONE transaction. If any table fails, none of them change."""
    create_tables(conn)
    with conn:
        write_results(conn, tables, run_date, rule_version)
