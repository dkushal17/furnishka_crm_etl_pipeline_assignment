"""Cleaning functions. One small function per rule, so each can be tested alone."""
import logging
import re
from datetime import datetime

log = logging.getLogger("etl.clean")

# The three formats seen in the files, tried in this order.
# The slash format is DAY/MONTH. The data proves it: see slash_evidence().
DATE_FORMATS = ["%Y-%m-%d", "%d/%m/%Y", "%d-%b-%Y"]


def parse_date(text):
    """One date text -> 'YYYY-MM-DD'. Blank or not a real date -> None."""
    text = text.strip()
    if text == "":
        return None
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt).date().isoformat()
        except ValueError:
            pass  # not this format, try the next one
    return None


def is_ambiguous_date(text):
    """True for a slash date that is valid both ways, like 01/09/2026 (1 Sep or 9 Jan).
    We still read it as day/month, but we mark it as less certain."""
    parts = text.strip().split("/")
    if len(parts) != 3 or not all(p.isdigit() for p in parts[:2]):
        return False
    return int(parts[0]) <= 12 and int(parts[1]) <= 12


def clean_date_column(series, label):
    """Clean a whole column. A blank is missing; an unreadable value is bad and is logged."""
    cleaned = series.map(parse_date)
    blank = int((series.str.strip() == "").sum())
    bad = int(cleaned.isna().sum()) - blank
    ambiguous = int(series.map(is_ambiguous_date).sum())
    log.info("%s: %d dates parsed, %d blank, %d unreadable, %d ambiguous (read as day/month)",
             label, int(cleaned.notna().sum()), blank, bad, ambiguous)
    if bad:
        log.warning("%s: %d unreadable dates set to null", label, bad)
    return cleaned


def slash_evidence(series):
    """Count what the slash dates say about day/month versus month/day."""
    parts = series.str.strip().str.extract(r"^(\d{1,2})/(\d{1,2})/\d{4}$").dropna().astype(int)
    first, second = parts[0], parts[1]
    return {
        "slash_dates": len(parts),
        "first_over_12": int((first > 12).sum()),    # first number must be the day
        "second_over_12": int((second > 12).sum()),  # would prove month/day; we expect 0
        "ambiguous": int(((first <= 12) & (second <= 12)).sum()),
    }


# Allowed shapes: 5000, $5000, 5,000, $24,000, 5000.50. Anything else is not trusted.
AMOUNT_SHAPE = re.compile(r"^\$?(\d{1,3}(,\d{3})+|\d+)(\.\d{1,2})?$")


def parse_amount(text):
    """One amount text -> a number. Blank or an unexpected shape -> None."""
    text = text.strip()
    if not AMOUNT_SHAPE.match(text):
        return None
    return float(text.replace("$", "").replace(",", ""))


def clean_amount_column(series, label):
    """Clean a whole column. A blank is missing; an unexpected shape is bad and is logged."""
    cleaned = series.map(parse_amount).astype("float64")
    blank = int((series.str.strip() == "").sum())
    bad = int(cleaned.isna().sum()) - blank
    log.info("%s: %d amounts parsed, %d blank, %d unreadable",
             label, int(cleaned.notna().sum()), blank, bad)
    if bad:
        log.warning("%s: %d unreadable amounts set to null", label, bad)
    return cleaned


# ---------------------------------------------------------------- text fields

# One standard name per country. Keys are lower case, so spelling and case do not matter.
COUNTRY_MAP = {
    "usa": "United States", "us": "United States", "united states": "United States",
    "uk": "United Kingdom", "united kingdom": "United Kingdom",
    "india": "India", "in": "India",
    "germany": "Germany",
    "uae": "United Arab Emirates",
}
# Lower case first, then map. Anything not listed is "unknown" and is flagged.
STATUS_MAP = {s: s for s in ["new", "working", "qualified", "converted", "disqualified", "lost"]}

# One @, something before it, a dot in the domain, no spaces.
EMAIL_SHAPE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
MIN_PHONE_DIGITS = 10


def clean_email(text):
    """Trim and lower-case. Blank -> None. Returns (email, is_valid)."""
    email = text.strip().lower()
    if email == "":
        return None, False
    return email, bool(EMAIL_SHAPE.match(email))


def clean_phone(text):
    """Keep digits only. Blank -> None. Returns (digits, is_valid). Valid = 10+ digits."""
    digits = re.sub(r"\D", "", text)
    if digits == "":
        return None, False
    return digits, len(digits) >= MIN_PHONE_DIGITS


def clean_country(text):
    """Map spellings to one name. Blank -> None. An unlisted country is kept as written."""
    key = text.strip().lower()
    if key == "":
        return None
    return COUNTRY_MAP.get(key, text.strip())


def clean_status(text):
    """Lower-case then map. Blank or unlisted -> None (the lead will need review)."""
    return STATUS_MAP.get(text.strip().lower())


def clean_company_size(text):
    """Employees as a whole number. Blank or not a number -> None."""
    text = text.strip()
    return int(text) if text.isdigit() else None


def clean_lead_fields(leads):
    """Return a copy of the leads with cleaned columns added. Nothing is dropped here."""
    out = leads.copy()
    emails = out["email"].map(clean_email)
    phones = out["phone"].map(clean_phone)
    out["email_clean"] = emails.map(lambda pair: pair[0])
    out["email_valid"] = emails.map(lambda pair: pair[1])
    out["phone_clean"] = phones.map(lambda pair: pair[0])
    out["phone_valid"] = phones.map(lambda pair: pair[1])
    out["country_clean"] = out["country"].map(clean_country)
    out["status_clean"] = out["lead_status"].map(clean_status)
    out["company_size_num"] = out["company_size"].map(clean_company_size)
    out["created_date_clean"] = out["created_date"].map(parse_date)
    out["created_date_ambiguous"] = out["created_date"].map(is_ambiguous_date)
    for col in ["first_name", "last_name", "company", "industry", "source", "owner"]:
        out[col] = out[col].str.strip()

    unmapped = out.loc[out["country_clean"].notna() & ~out["country_clean"].isin(COUNTRY_MAP.values()), "country"]
    log.info("leads: %d valid emails, %d invalid, %d blank | %d valid phones, %d invalid, %d blank",
             int(out.email_valid.sum()), int((out.email_clean.notna() & ~out.email_valid).sum()),
             int(out.email_clean.isna().sum()), int(out.phone_valid.sum()),
             int((out.phone_clean.notna() & ~out.phone_valid).sum()), int(out.phone_clean.isna().sum()))
    if len(unmapped):
        log.warning("leads: %d countries not in the map: %s", len(unmapped), sorted(set(unmapped)))
    if out["status_clean"].isna().any():
        log.warning("leads: %d unknown or blank statuses", int(out["status_clean"].isna().sum()))
    return out


# ---------------------------------------------------------------- child tables

ACTIVITY_TYPES = {t: t for t in ["web_visit", "email_open", "form_submit", "call", "meeting", "demo_request"]}
STAGES = {s.lower(): s for s in ["Qualification", "Proposal", "Negotiation", "Closed Won", "Closed Lost"]}
TICKET_STATUSES = {s.lower(): s for s in ["Open", "Pending", "Escalated", "Closed"]}
SEVERITIES = {s.lower(): s for s in ["Low", "Medium", "High"]}


def _lookup(series, allowed, label):
    """Trim, lower-case, map to the standard spelling. Unknown -> null, and it is logged."""
    cleaned = series.str.strip().str.lower().map(allowed)
    unknown = int(cleaned.isna().sum())
    if unknown:
        log.warning("%s: %d unknown values set to null: %s", label, unknown,
                    sorted(set(series[cleaned.isna()])))
    return cleaned


def clean_child_fields(frames):
    """Clean the values of activities, opportunities, orders and tickets. No rows are removed here."""
    out = {name: frames[name].copy() for name in ["activities", "opportunities", "orders", "tickets"]}
    for df in out.values():
        df["lead_id"] = df["lead_id"].str.strip()

    a = out["activities"]
    a["activity_type"] = _lookup(a["activity_type"], ACTIVITY_TYPES, "activities.activity_type")
    a["activity_date"] = clean_date_column(a["activity_date"], "activities.activity_date")

    o = out["opportunities"]
    o["stage"] = _lookup(o["stage"], STAGES, "opportunities.stage")
    o["amount"] = clean_amount_column(o["amount"], "opportunities.amount")
    o["close_date"] = clean_date_column(o["close_date"], "opportunities.close_date")

    r = out["orders"]
    r["amount"] = clean_amount_column(r["amount"], "orders.amount")
    r["order_date"] = clean_date_column(r["order_date"], "orders.order_date")
    r["contract_end_date"] = clean_date_column(r["contract_end_date"], "orders.contract_end_date")
    backwards = int((r["contract_end_date"] <= r["order_date"]).sum())
    if backwards:  # a quality warning only: the row is kept
        log.warning("orders: %d contracts end on or before the order date", backwards)

    t = out["tickets"]
    t["status"] = _lookup(t["status"], TICKET_STATUSES, "tickets.status")
    t["severity"] = _lookup(t["severity"], SEVERITIES, "tickets.severity")
    t["opened_date"] = clean_date_column(t["opened_date"], "tickets.opened_date")
    return out
