"""One work-queue file per team, plus the rejects file."""
import logging
import os
import re
from pathlib import Path

import pandas as pd

from logic import PRIORITY_RANK, TEAMS
from quality import reconcile

log = logging.getLogger("etl.queues")

QUEUE_COLUMNS = ["lead_id", "name", "company", "email", "phone", "stage", "priority", "score", "reason",
                 "renewal_due", "contract_end", "lifetime_value", "owner", "team", "run_date"]

# Inside each priority: the nearest deadline first, then the highest score. Win-back has no deadline,
# so there the money a customer used to bring in comes first (120,000 before 5,000).
DEFAULT_SORT = (["_rank", "renewal_due", "score", "lead_id"], [True, True, False, True])
TEAM_SORT = {"Win-back": (["_rank", "lifetime_value", "score", "lead_id"], [True, False, False, True])}


def team_slug(team):
    """'Win-back' -> 'win_back'. Used in the file name."""
    return re.sub(r"[^a-z0-9]+", "_", team.lower()).strip("_")


def build_queues(routing, clean_leads, run_date):
    """One table per team, EVERY team present even when empty.
    Sorted so the first row is the first call: priority, then nearest deadline (Win-back: highest lifetime value),
    then highest score."""
    contact = clean_leads[["lead_id", "company", "email", "phone", "phone_valid"]].copy()
    # A rep must not dial 12345. An invalid phone is blank in the queue (clean_leads keeps it, with phone_valid).
    contact["phone"] = contact["phone"].where(contact["phone_valid"].astype(bool))
    table = routing.merge(contact, on="lead_id", how="left", validate="one_to_one").assign(run_date=str(run_date))
    table["_rank"] = table["priority"].map(PRIORITY_RANK)
    queues = {}
    for team in TEAMS:
        by, ascending = TEAM_SORT.get(team, DEFAULT_SORT)
        rows = table[table["team"] == team].sort_values(by, ascending=ascending, na_position="last")
        queues[team] = rows[QUEUE_COLUMNS].reset_index(drop=True)
    reconcile("queue files", len(clean_leads), sum(len(q) for q in queues.values()), 0)
    return queues


def _write_csv(df, path):
    """Write to a temporary file, then replace: a crash never leaves a half-written queue."""
    temp = Path(str(path) + ".tmp")
    df.to_csv(temp, index=False, lineterminator="\n")
    os.replace(temp, path)


def write_queues(queues, rejects, folder):
    """Write queue_<team>.csv for every team and rejects.csv. Returns {file name: rows}."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    written = {}
    for team, df in queues.items():
        name = f"queue_{team_slug(team)}.csv"
        _write_csv(df, folder / name)
        written[name] = len(df)
    for old in folder.glob("queue_*.csv"):            # a renamed or removed team leaves no stale file behind
        if old.name not in written:
            old.unlink()
            log.info("removed stale queue file %s", old.name)
    _write_csv(rejects, folder / "rejects.csv")
    written["rejects.csv"] = len(rejects)
    log.info("files written: %s", written)
    return written
