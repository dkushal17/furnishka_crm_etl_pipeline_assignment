"""Read the five CSV files as text, check them, copy them into the raw layer."""
import logging
from pathlib import Path

import pandas as pd

log = logging.getLogger("etl.extract")

# The columns each file must have. This is a contract with the source system,
# not a business rule, so it lives here and not in settings.toml.
EXPECTED_COLUMNS = {
    "leads": ["lead_id", "first_name", "last_name", "email", "phone", "company",
              "company_size", "industry", "country", "source", "lead_status",
              "created_date", "owner"],
    "activities": ["activity_id", "lead_id", "activity_type", "activity_date"],
    "opportunities": ["opp_id", "lead_id", "stage", "amount", "close_date"],
    "orders": ["order_id", "lead_id", "order_date", "amount", "contract_end_date"],
    "tickets": ["ticket_id", "lead_id", "opened_date", "status", "severity"],
}


class ExtractError(Exception):
    """The input is not good enough to run. The run must stop."""


def read_source(name, folder):
    """Read one CSV as text. Stop with a clear message if it cannot be trusted."""
    path = Path(folder) / f"{name}.csv"
    if not path.exists():
        raise ExtractError(f"{name}: file not found at {path}")
    try:
        # dtype=str: no type guessing. keep_default_na=False: a blank stays '' (not NaN).
        df = pd.read_csv(path, dtype=str, keep_default_na=False)
    except pd.errors.EmptyDataError:
        raise ExtractError(f"{name}: file is empty")
    except pd.errors.ParserError as err:
        raise ExtractError(f"{name}: file cannot be read ({err})")
    if df.empty:
        raise ExtractError(f"{name}: file has a header but no rows")

    expected = EXPECTED_COLUMNS[name]
    missing = [c for c in expected if c not in df.columns]
    if missing:
        raise ExtractError(f"{name}: missing column(s) {missing}")
    extra = [c for c in df.columns if c not in expected]
    if extra:
        log.warning("%s: extra column(s) %s ignored", name, extra)

    df = df[expected]
    # Row number inside the file (1 = first data row), so any row can be traced back.
    df.insert(0, "source_row", range(1, len(df) + 1))
    log.info("%s: read %d rows", name, len(df))
    return df


def extract_all(folder):
    """Read all five files. If any one fails, nothing has been written yet."""
    return {name: read_source(name, folder) for name in EXPECTED_COLUMNS}


def create_raw_tables(conn, frames):
    """Create the raw_* tables if they do not exist yet."""
    for name in frames:
        cols = ", ".join(f"{c} TEXT" for c in EXPECTED_COLUMNS[name])
        conn.execute(f"CREATE TABLE IF NOT EXISTS raw_{name} "
                     f"(run_date TEXT, source_row INTEGER, {cols})")


def write_raw(conn, frames, run_date):
    """Replace this run_date's raw rows. No commit here: the caller owns the transaction,
    so raw, clean and curated can all succeed or all fail together."""
    run_date = str(run_date)
    for name, df in frames.items():
        marks = ", ".join("?" * (len(df.columns) + 1))
        conn.execute(f"DELETE FROM raw_{name} WHERE run_date = ?", (run_date,))
        rows = [(run_date, int(r[0]), *r[1:]) for r in df.itertuples(index=False, name=None)]
        conn.executemany(f"INSERT INTO raw_{name} VALUES ({marks})", rows)
        log.info("raw_%s: loaded %d rows for %s", name, len(rows), run_date)


def load_raw(conn, frames, run_date):
    """Stand-alone raw load in its own transaction (used by tests and by main below)."""
    create_raw_tables(conn, frames)
    with conn:
        write_raw(conn, frames, run_date)
