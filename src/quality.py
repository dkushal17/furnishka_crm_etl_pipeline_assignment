"""Data quality: quarantine bad rows with a reason, merge duplicates, attach children.
Nothing is dropped silently: every removed row goes to the rejects table or the id map."""
import logging

import pandas as pd

from clean import clean_phone

log = logging.getLogger("etl.quality")

REJECT_COLUMNS = ["source_table", "source_row", "source_id", "reason_code", "detail"]


class ReconciliationError(Exception):
    """Rows in do not equal rows kept + rejected (+ merged). The run must stop."""


def make_rejects(df, table, id_col, reason_code, detail):
    """Build reject rows for the rows of `df`. `detail` is one text or one text per row."""
    detail = detail.values if hasattr(detail, "values") else detail
    return pd.DataFrame({
        "source_table": table,
        "source_row": df["source_row"].values,   # position in the raw file, for tracing
        "source_id": df[id_col].values,
        "reason_code": reason_code,
        "detail": detail,
    }, columns=REJECT_COLUMNS)


def reconcile(label, rows_in, kept, rejected, merged=0):
    """Prove nothing vanished: rows in = kept + rejected + merged."""
    if rows_in != kept + rejected + merged:
        raise ReconciliationError(
            f"{label}: {rows_in} rows in but {kept} kept + {rejected} rejected + {merged} merged "
            f"= {kept + rejected + merged}")
    log.info("%s: %d in = %d kept + %d rejected + %d merged  OK", label, rows_in, kept, rejected, merged)


def _contact_problem(valid, cleaned, kind):
    if valid:
        return f"{kind} ok"
    return f"{kind} blank" if cleaned is None or pd.isna(cleaned) else f"{kind} invalid"


def quarantine_leads(leads):
    """A lead is unusable only if it has NO valid email AND NO valid phone.
    A bad phone alone, or a bad email alone, does not reject a lead."""
    unusable = ~leads["email_valid"] & ~leads["phone_valid"]
    detail = leads[unusable].apply(
        lambda r: _contact_problem(r.email_valid, r.email_clean, "email") + ", "
        + _contact_problem(r.phone_valid, r.phone_clean, "phone"), axis=1)
    rejects = make_rejects(leads[unusable], "leads", "lead_id", "no_valid_contact", detail)
    kept = leads[~unusable].copy()
    reconcile("leads (quarantine)", len(leads), len(kept), len(rejects))
    return kept, rejects


# ---------------------------------------------------------------- de-duplicate leads

# Blank fields on the kept lead are filled from its duplicates. Never overwritten.
FILL_COLUMNS = ["phone_clean", "company", "company_size_num", "industry", "country_clean", "source", "owner"]


def _blank(value):
    return value is None or (isinstance(value, float) and pd.isna(value)) or value == ""


def dedupe_leads(leads):
    """Same valid email = same person. Keep the earliest created_date (then the lowest id).
    Returns (kept_leads, id_map). id_map has one row per input lead: duplicate -> kept id."""
    leads = leads.copy()
    # Only valid emails are matched. Two blank or invalid emails are NOT the same person.
    has_key = leads["email_valid"]
    order = leads.assign(_created=leads["created_date_clean"].fillna("9999-12-31")) \
                 .sort_values(["_created", "lead_id"])
    keep_id = {}
    for _, group in order[has_key.reindex(order.index)].groupby("email_clean", sort=False):
        survivor = group["lead_id"].iloc[0]
        for lead_id in group["lead_id"]:
            keep_id[lead_id] = survivor

    leads["kept_id"] = leads["lead_id"].map(lambda i: keep_id.get(i, i))  # not in a group: keeps itself

    filled = 0
    kept_rows = []
    for kept_id, group in leads.groupby("kept_id", sort=False):
        survivor = group[group["lead_id"] == kept_id].iloc[0].copy()
        others = order[order["lead_id"].isin(group["lead_id"]) & (order["lead_id"] != kept_id)]
        for col in FILL_COLUMNS:
            if _blank(survivor[col]):
                for value in others[col]:
                    if not _blank(value):
                        survivor[col] = value
                        filled += 1
                        break
        kept_rows.append(survivor)
    kept = pd.DataFrame(kept_rows).drop(columns=["kept_id"]).reset_index(drop=True)
    # A phone filled from a duplicate must be checked like any other phone.
    phones = kept["phone_clean"].map(lambda p: clean_phone(p)[1] if not _blank(p) else False)
    kept["phone_valid"] = phones

    id_map = pd.DataFrame({
        "duplicate_id": leads["lead_id"],
        "kept_id": leads["kept_id"],
        "reason": (leads["lead_id"] != leads["kept_id"]).map({True: "duplicate_email", False: "kept"}),
    })
    merged = int((id_map["reason"] == "duplicate_email").sum())
    log.info("leads (dedupe): %d duplicate leads merged, %d blank fields filled", merged, filled)
    reconcile("leads (dedupe)", len(leads), len(kept), 0, merged=merged)
    return kept, id_map


def merged_rejects(leads, id_map):
    """One rejects row per merged duplicate, so the rejects file shows EVERY lead that left clean_leads.
    The row names the kept lead, where its activities, orders, tickets and opportunities now live."""
    merged = id_map[id_map["reason"] == "duplicate_email"]
    rows = leads.set_index("lead_id").loc[merged["duplicate_id"]].reset_index()
    detail = ("same email as " + merged["kept_id"].values + ": merged into " + merged["kept_id"].values
              + ", its child rows now belong to " + merged["kept_id"].values)
    return make_rejects(rows, "leads", "lead_id", "merged_duplicate", pd.Series(detail))


# ---------------------------------------------------------------- re-attach and clean children

CHILD_IDS = {"activities": "activity_id", "opportunities": "opp_id", "orders": "order_id", "tickets": "ticket_id"}


def attach_children(children, id_map, rejected_lead_ids, today):
    """Move each child row to the kept lead and set aside the ones that cannot be used.

    Every row gets at most ONE reason, checked in this order:
      duplicate_row -> lead_rejected -> orphan_lead -> (activities only) future_dated / unreadable_date.
    Returns (clean_children, rejects). Rows in = kept + rejected, checked for every table."""
    known = id_map.set_index("duplicate_id")["kept_id"]    # every lead id that survived or was merged
    rejected_lead_ids = set(rejected_lead_ids)
    clean, all_rejects = {}, []

    for table, id_col in CHILD_IDS.items():
        df = children[table].copy()
        rejects = []

        repeated = df[id_col].duplicated(keep="first")      # the 2nd, 3rd ... copy of the same id
        rejects.append(make_rejects(df[repeated], table, id_col, "duplicate_row",
                                    "same " + id_col + " already seen earlier in the file"))
        df = df[~repeated]

        gone = df["lead_id"].isin(rejected_lead_ids)
        rejects.append(make_rejects(df[gone], table, id_col, "lead_rejected",
                                    "its lead " + df[gone]["lead_id"] + " was quarantined"))
        df = df[~gone]

        orphan = ~df["lead_id"].isin(known.index)
        rejects.append(make_rejects(df[orphan], table, id_col, "orphan_lead",
                                    "lead " + df[orphan]["lead_id"] + " does not exist"))
        df = df[~orphan]

        if table == "activities":
            unreadable = df["activity_date"].isna() | df["activity_type"].isna()
            rejects.append(make_rejects(df[unreadable], table, id_col, "unreadable_value",
                                        "activity date or type could not be read"))
            df = df[~unreadable]
            future = df["activity_date"] > today.isoformat()   # cannot have happened yet
            rejects.append(make_rejects(df[future], table, id_col, "future_dated",
                                        "activity dated " + df[future]["activity_date"] + " is after today"))
            df = df[~future]

        # The move itself: point the row at the lead that was kept.
        df["source_lead_id"] = df["lead_id"]
        df["lead_id"] = df["lead_id"].map(known)
        moved = int((df["lead_id"] != df["source_lead_id"]).sum())

        rejects = pd.concat(rejects, ignore_index=True)
        reconcile(table, len(children[table]), len(df), len(rejects))
        log.info("%s: %d rows moved to the kept lead, %s", table, moved,
                 rejects["reason_code"].value_counts().to_dict() or "no rejects")
        clean[table] = df.reset_index(drop=True)
        all_rejects.append(rejects)

    return clean, pd.concat(all_rejects, ignore_index=True)
