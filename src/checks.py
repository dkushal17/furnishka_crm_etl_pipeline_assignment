"""Data-quality checks that never change a row and never change routing.
Activities dated before the lead was created are NOT checked: every activity is inbound (Assumption 19),
so people interact first and become a lead afterwards. That is expected, not a data problem.
They count suspicious patterns, log them, and write output/data_quality_report.md for a person to review."""
import logging

import pandas as pd

from clean import is_ambiguous_date

log = logging.getLogger("etl.checks")


def _month_day(text):
    """The OTHER reading of an ambiguous slash date: 01/09/2026 -> 2026-01-09."""
    m, d, y = text.strip().split("/")
    return f"{y}-{int(m):02d}-{int(d):02d}"


def _examples(df, cols, n=3):
    return [", ".join(str(v) for v in row) for row in df[cols].head(n).itertuples(index=False)]


def quality_checks(raw, tables, today):
    """Return {check name: {'count', 'level', 'meaning', 'examples'}}.
    level 'note' = expected or explainable; 'warning' = a data problem someone should fix."""
    today = today.isoformat()
    leads = tables["clean_leads"].set_index("lead_id")
    created = leads["created_date"]
    tickets = tables["clean_tickets"]
    first_order = tables["clean_orders"].groupby("lead_id")["order_date"].min()
    out = {}

    # 1. Ticket opened before the lead was created, while the first order is even earlier:
    #    buying came first, so created_date must be wrong.
    t = tickets.assign(created=tickets["lead_id"].map(created), first_order=tickets["lead_id"].map(first_order))
    wrong_created = t[(t["opened_date"] < t["created"]) & (t["first_order"] <= t["opened_date"])]
    out["created_date_after_order_and_ticket"] = {
        "count": len(wrong_created), "level": "warning",
        "meaning": f"tickets on {wrong_created['lead_id'].nunique()} customers who bought and complained "
                   "before their created_date: created_date is wrong for them",
        "examples": _examples(wrong_created, ["ticket_id", "lead_id", "first_order", "opened_date", "created"])}

    # 2. Ticket opened before the customer's first order (trial, pre-sales, wrong date or wrong link).
    before_order = t[t["first_order"].notna() & (t["opened_date"] < t["first_order"])]
    out["ticket_before_first_order"] = {
        "count": len(before_order), "level": "note",
        "meaning": "tickets opened before the customer's first order",
        "examples": _examples(before_order, ["ticket_id", "lead_id", "opened_date", "first_order", "status"])}

    # 3. Customers whose first order is dated before their created_date.
    fo = first_order.to_frame("first_order").join(created)
    out["order_before_lead_created"] = {
        "count": int((fo["first_order"] < fo["created_date"]).sum()), "level": "note",
        "meaning": "customers whose first order is before created_date (customer rules never use created_date)",
        "examples": []}

    # 4. Date-format check: read each ambiguous date both ways and see which reading is impossible
    #    (after today, or an activity/ticket before its lead existed). Only month/day fitting = the format may have changed.
    fits = {"only_day_month": 0, "only_month_day": 0, "both": 0, "neither": 0}
    flagged = []
    for table, col in [("activities", "activity_date"), ("tickets", "opened_date")]:
        text = raw[table].set_index("source_row")[col]
        clean = tables[f"clean_{table}"]
        for row in clean.itertuples(index=False):
            original = text[row.source_row]
            if not is_ambiguous_date(original):
                continue
            born = created.get(row.lead_id)
            def impossible(day):
                return day > today or (born is not None and not pd.isna(born) and day < born)
            dm_bad, md_bad = impossible(getattr(row, col)), impossible(_month_day(original))
            key = ("neither" if dm_bad and md_bad else "only_month_day" if dm_bad
                   else "only_day_month" if md_bad else "both")
            fits[key] += 1
            if key == "only_month_day":
                flagged.append(f"{table} source_row {row.source_row}: {original}")
    out["ambiguous_date_reads_month_day"] = {
        "count": fits["only_month_day"], "level": "warning",
        "meaning": f"ambiguous slash dates that only make sense as month/day (expected 0). All results: {fits}",
        "examples": flagged[:3]}

    for name, check in out.items():
        level = logging.WARNING if check["level"] == "warning" and check["count"] else logging.INFO
        log.log(level, "quality %s: %s %s", check["level"], check["count"], check["meaning"])
    return out


def write_quality_report(report, path, run_date):
    lines = [f"# Data-quality report (run {run_date})", "",
             "These checks never change a row or a routing decision. "
             "A **warning** is a data problem to fix at the source; a **note** is explainable or expected.", "",
             "| Check | Level | Count | Meaning | Examples |", "|---|---|---|---|---|"]
    for name, c in report.items():
        lines.append(f"| `{name}` | {c['level']} | {c['count']} | {c['meaning']} | {'<br>'.join(c['examples'])} |")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
