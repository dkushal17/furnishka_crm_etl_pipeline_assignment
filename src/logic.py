"""Business logic: lead score, customer facts, routing, priority and reason.
Every number comes from settings.toml. 'Today' is always passed in, never read from the clock."""
from datetime import date

import pandas as pd


def to_date(text):
    """'2026-11-16' -> date. Missing -> None."""
    return None if text is None or pd.isna(text) else date.fromisoformat(text)


# ---------------------------------------------------------------- lead score

def age_factor(age_days, settings):
    """Last 30 days: full points. 31 to 90 days: half. Older: zero."""
    s = settings["score"]
    if age_days <= s["full_weight_days"]:
        return 1.0
    if age_days <= s["half_weight_days"]:
        return 0.5
    return 0.0


def score_one(activities, settings, today):
    """Score for one lead. `activities` is a list of (activity_type, 'YYYY-MM-DD').
    Points per type are summed, then capped per type (so 50 cheap clicks do not look like a buyer)."""
    points, caps = settings["score"]["points"], settings["score"]["caps"]
    per_type = {}
    for kind, when in activities:
        age = (today - date.fromisoformat(when)).days
        if age < 0:                      # future activity: ignored (it should already be rejected)
            continue
        per_type[kind] = per_type.get(kind, 0.0) + points[kind] * age_factor(age, settings)
    total = sum(min(value, caps[kind]) if kind in caps else value for kind, value in per_type.items())
    return round(total, 1)


def score_leads(lead_ids, activities, settings, today):
    """One row per lead: score, last activity date, and whether a recent demo / form happened."""
    w = settings["windows"]
    by_lead = {lid: [] for lid in lead_ids}
    for lid, kind, when in zip(activities["lead_id"], activities["activity_type"], activities["activity_date"]):
        if lid in by_lead:
            by_lead[lid].append((kind, when))

    rows = []
    for lid, acts in by_lead.items():
        ages = [((today - date.fromisoformat(when)).days, kind) for kind, when in acts]
        rows.append({
            "lead_id": lid,
            "score": score_one(acts, settings, today),
            "activity_count": len(acts),
            "last_activity_date": max((when for _, when in acts), default=None),
            "recent_demo": any(k == "demo_request" and 0 <= a <= w["recent_demo_days"] for a, k in ages),
            "recent_demo_or_form": any(k in ("demo_request", "form_submit") and 0 <= a <= w["lost_recontact_days"]
                                       for a, k in ages),
        })
    return pd.DataFrame(rows)


# ---------------------------------------------------------------- customer facts

OPEN_STAGES = {"Qualification", "Proposal", "Negotiation"}


def _none(value):
    """pandas missing values (NaN, NaT, None) all become None."""
    return None if value is None or (not isinstance(value, str) and pd.isna(value)) else value


def build_facts(leads, clean, scores, settings, today):
    """One dict of facts per lead. These are the only inputs the routing rules read.
    `problems` lists contradictions in the data; a lead with a problem goes to Needs Review."""
    w = settings["windows"]
    score_by = scores.set_index("lead_id").to_dict("index")
    orders = {k: g for k, g in clean["orders"].groupby("lead_id")}
    tickets = {k: g for k, g in clean["tickets"].groupby("lead_id")}
    opps = {k: g for k, g in clean["opportunities"].groupby("lead_id")}
    wb = settings["win_back"]
    signals = clean["activities"][clean["activities"]["activity_type"].isin(wb["signal_types"])]
    signals = {k: g for k, g in signals.groupby("lead_id")}

    facts = []
    for lead in leads.to_dict("records"):
        lid = lead["lead_id"]
        problems = []
        status = _none(lead["status_clean"])
        employees = _none(lead["company_size_num"])
        f = {
            "lead_id": lid, "name": f"{lead['first_name']} {lead['last_name']}".strip(),
            "status": status, "employees": None if employees is None else int(employees),
            "created_date": _none(lead["created_date_clean"]), "source": lead["source"],
            "owner": lead["owner"] or None, **score_by[lid],
        }
        f["last_activity_date"] = _none(f["last_activity_date"])

        # --- orders: customer or not, first and latest contract
        mine = orders.get(lid)
        f["is_customer"] = mine is not None
        f.update(first_order_date=None, first_order_amount=None, latest_contract_end=None, latest_order_amount=None,
                 lifetime_value=None)
        if mine is not None:
            f["lifetime_value"] = float(mine["amount"].sum())      # all orders so far (unreadable amounts count as 0)
            dated = mine.dropna(subset=["order_date"]).sort_values("order_date")
            ended = mine.dropna(subset=["contract_end_date"]).sort_values("contract_end_date")
            if len(dated) < len(mine) or len(ended) < len(mine):
                problems.append("an order has an unreadable date")
            if len(dated):
                f["first_order_date"] = dated["order_date"].iloc[0]
                f["first_order_amount"] = _none(dated["amount"].iloc[0])
            if len(ended):
                f["latest_contract_end"] = ended["contract_end_date"].iloc[-1]
                f["latest_order_amount"] = _none(ended["amount"].iloc[-1])

        # --- tickets: what is unsolved, what is serious
        serious, medium, recent_closed = [], 0, 0
        unsolved = 0
        for t in tickets.get(lid, pd.DataFrame()).to_dict("records"):
            if _none(t["status"]) is None or _none(t["severity"]) is None:
                problems.append(f"ticket {t['ticket_id']} has an unknown status or severity")
                continue
            is_open = t["status"] != "Closed"
            is_serious = is_open and (t["severity"] == "High" or t["status"] == "Escalated")
            unsolved += is_open
            if is_serious:
                serious.append(f"{t['ticket_id']} ({t['severity']}, {t['status']}, opened {t['opened_date']})")
            elif is_open and t["severity"] == "Medium":
                medium += 1
            opened = to_date(_none(t["opened_date"]))
            if (not is_open and t["severity"] == "High" and opened
                    and 0 <= (today - opened).days <= w["recent_ticket_days"]):
                recent_closed += 1
        f.update(unsolved_tickets=unsolved, serious_tickets=serious, unsolved_medium=medium,
                 recent_closed_serious=recent_closed)

        # --- a strong sign of interest (meeting, call, demo, form) in the last signal_days: used for Win-back
        f["recent_signal"] = None
        for a in signals.get(lid, pd.DataFrame(columns=["activity_type", "activity_date"])) \
                .sort_values("activity_date", ascending=False).to_dict("records"):
            when = to_date(_none(a["activity_date"]))
            if when and 0 <= (today - when).days <= wb["signal_days"]:
                f["recent_signal"] = f"{a['activity_type']} on {a['activity_date']}"     # the latest one
                break

        # --- opportunities
        mine_opps = opps.get(lid, pd.DataFrame(columns=["stage", "amount"]))
        open_opps = mine_opps[mine_opps["stage"].isin(OPEN_STAGES)]
        f["open_opps"] = len(open_opps)
        f["largest_open_amount"] = _none(open_opps["amount"].max()) if len(open_opps) else None
        f["won_opps"] = int((mine_opps["stage"] == "Closed Won").sum())

        # --- contradictions: send to Needs Review, never silently into a normal queue
        if status is None:
            problems.append("lead status is missing or unknown")
        if status == "converted" and not f["is_customer"]:
            problems.append("status is Converted but there is no order")
        if f["won_opps"] and not f["is_customer"]:
            problems.append("has a Closed Won opportunity but no order")
        f["problems"] = problems
        facts.append(f)
    return facts


# ---------------------------------------------------------------- routing

ONBOARDING_TEAM = "Customer Success (Onboarding)"   # the team name used in the brief; the stage is "Onboarding"
TEAMS = ["Service", "Renewals", "Win-back", ONBOARDING_TEAM, "Account Management", "No Action",
         "Inside Sales", "Enterprise Sales", "Marketing Nurture", "Reactivation", "Needs Review"]


def days_between(later, earlier):
    return (later - earlier).days


def renewal_window_days(amount, settings):
    """Bigger contracts need earlier contact. An unknown amount is treated as the smallest tier."""
    r = settings["renewal"]
    if amount is not None and amount >= r["big_amount"]:
        return r["window_days_big"]
    if amount is not None and amount >= r["mid_amount"]:
        return r["window_days_mid"]
    return r["window_days_small"]


def onboarding_days(facts, settings):
    """Employees first. If employees are blank, use the first order's amount."""
    o, employees, amount = settings["onboarding"], facts["employees"], facts["first_order_amount"]
    if employees is not None:
        if employees >= o["employees_big"]:
            return o["days_big"]
        return o["days_mid"] if employees >= o["employees_mid"] else o["days_small"]
    if amount is not None and amount >= o["amount_big"]:
        return o["days_big"]
    if amount is not None and amount >= o["amount_mid"]:
        return o["days_mid"]
    return o["days_small"]


def sales_team(facts, settings):
    """Enterprise Sales for big companies or big deals, otherwise Inside Sales."""
    s = settings["sales"]
    big_company = facts["employees"] is not None and facts["employees"] >= s["enterprise_employees"]
    big_deal = facts["largest_open_amount"] is not None and facts["largest_open_amount"] >= s["enterprise_deal_amount"]
    return "Enterprise Sales" if big_company or big_deal else "Inside Sales"


def _customer_stage(f, settings, today):
    """Rows 2 to 6 of the routing table."""
    r = settings["renewal"]
    end = to_date(f["latest_contract_end"])
    info = {"contract_end": f["latest_contract_end"]}
    if end >= today:                                                   # contract still running
        days_left = days_between(end, today)
        window = renewal_window_days(f["latest_order_amount"], settings)
        info.update(days_left=days_left, window=window)
        if days_left <= window:
            return "Renewal Due", "Renewals", 2, info
    else:                                                              # contract has ended
        days_ago = days_between(today, end)
        info.update(days_ago=days_ago)
        if days_ago <= r["overdue_grace_days"]:
            return "Renewal Overdue", "Renewals", 3, info
        # Churned. Past the Win-back period, nobody calls them any more: Marketing Nurture emails them instead.
        # A customer who is active again (meeting, call, demo, form) stays with Win-back however long ago they left.
        if days_ago > settings["win_back"]["max_days"] and not f["recent_signal"]:
            info.update(past_win_back=True)
            return "Churned", "Marketing Nurture", 4, info
        return "Churned", "Win-back", 4, info
    first = to_date(f["first_order_date"])
    allowed = onboarding_days(f, settings)
    since = days_between(today, first)
    info.update(days_since_first_order=since, onboarding_days=allowed)
    if 0 <= since <= allowed:
        return "Onboarding", ONBOARDING_TEAM, 5, info
    return "Active Customer", "Account Management", 6, info


def _lead_stage(f, settings, today):
    """Rows 7 to 13 of the routing table (leads who are not customers)."""
    t, w = settings["thresholds"], settings["windows"]
    info = {}
    if f["status"] == "disqualified":
        return "Disqualified", "No Action", 7, info
    if f["open_opps"] > 0:
        return "Opportunity", sales_team(f, settings), 8, info
    if f["status"] == "lost" and not f["recent_demo_or_form"]:
        return "Lost", "Marketing Nurture", 9, info
    if f["recent_demo"] or f["score"] >= t["sql_score"] or f["status"] == "qualified":
        return "SQL", sales_team(f, settings), 10, info
    last = to_date(f["last_activity_date"])
    created = to_date(f["created_date"])
    quiet = last is None or days_between(today, last) > w["dormant_days"]
    old = created is not None and days_between(today, created) > w["dormant_days"]
    if quiet and old:
        info["days_since_activity"] = None if last is None else days_between(today, last)
        return "Dormant", "Reactivation", 11, info
    if f["score"] >= t["mql_score"]:
        return "MQL", "Marketing Nurture", 12, info
    return "Subscriber", "Marketing Nurture", 13, info


def decide(f, settings, today):
    """Choose exactly one stage and one team. The first matching rule wins.
    Order: data problems, then serious tickets, then customer rules, then lead rules."""
    if f["problems"]:
        return {"stage": "Needs Review", "team": "Needs Review", "rule": 0, "base_stage": "Needs Review", "info": {}}
    stage, team, rule, info = (_customer_stage if f["is_customer"] else _lead_stage)(f, settings, today)
    if f["serious_tickets"]:                       # row 1: Service owns the lead, the stage still shows where it is
        return {"stage": stage, "team": "Service", "rule": 1, "base_stage": stage, "info": info,
                "would_be_team": team}
    return {"stage": stage, "team": team, "rule": rule, "base_stage": stage, "info": info}


# ---------------------------------------------------------------- priority and reason

PRIORITY_RANK = {"High": 0, "Medium": 1, "Low": 2}


def priority_of(f, decision, settings):
    """High, Medium or Low. 'High' must stay rare, or the word stops meaning anything."""
    stage, team, info = decision["base_stage"], decision["team"], decision["info"]
    if team == "Service" or stage == "Renewal Overdue":
        return "High"
    if stage == "Renewal Due":
        soon = info["days_left"] <= settings["renewal"]["high_priority_days"]
        return "High" if soon or f["unsolved_medium"] > 0 else "Medium"
    if stage in ("Opportunity", "SQL") and f["recent_demo"]:
        return "High"
    if stage == "Churned" and f["recent_signal"]:         # a former customer reaching out again
        return "High"
    if stage == "Churned" and info.get("past_win_back"):   # past the Win-back period: emails only
        return "Low"
    if stage in ("Onboarding", "Opportunity", "SQL", "Churned", "Needs Review"):
        return "Medium"
    return "Low"


def _stage_sentence(f, decision, settings):
    stage, info = decision["base_stage"], decision["info"]
    r, t, w = settings["renewal"], settings["thresholds"], settings["windows"]
    if stage == "Renewal Due":
        return (f"Contract ends {info['contract_end']} ({info['days_left']} days); the renewal window is "
                f"{info['window']} days for a {f['latest_order_amount'] or 0:,.0f} contract.")
    if stage == "Renewal Overdue":
        return (f"Contract ended {info['contract_end']} ({info['days_ago']} days ago), inside the "
                f"{r['overdue_grace_days']}-day grace period.")
    if stage == "Churned":
        return (f"Contract ended {info['contract_end']} ({info['days_ago']} days ago), more than "
                f"{r['overdue_grace_days']} days with no new order.")
    if stage == "Onboarding":
        return (f"First order {f['first_order_date']} ({info['days_since_first_order']} days ago); "
                f"onboarding lasts {info['onboarding_days']} days.")
    if stage == "Active Customer":
        return f"Customer since {f['first_order_date']}; contract runs to {info['contract_end']}."
    if stage == "Disqualified":
        return "Status is Disqualified."
    if stage == "Opportunity":
        amount = f" largest {f['largest_open_amount']:,.0f}" if f["largest_open_amount"] else ""
        return f"{f['open_opps']} open opportunity(ies),{amount}.".replace(",.", ".")
    if stage == "Lost":
        return f"Status is Lost and no demo request or form in the last {w['lost_recontact_days']} days."
    if stage == "SQL":
        why = []
        if f["recent_demo"]:
            why.append(f"demo request in the last {w['recent_demo_days']} days")
        if f["score"] >= t["sql_score"]:
            why.append(f"score {f['score']:g} (SQL starts at {t['sql_score']})")
        if f["status"] == "qualified":
            why.append("the rep marked it Qualified")
        return "Ready for sales: " + "; ".join(why) + "."
    if stage == "Dormant":
        quiet = "no activity at all" if info["days_since_activity"] is None else f"no activity for {info['days_since_activity']} days"
        return f"{quiet.capitalize()} and created more than {w['dormant_days']} days ago."
    if stage == "MQL":
        return f"Interested: score {f['score']:g} (MQL starts at {t['mql_score']})."
    return f"Score {f['score']:g}, below {t['mql_score']}; not dormant."


def reason_of(f, decision, settings):
    """A sentence a team member can read, with the real numbers that caused the decision."""
    if decision["stage"] == "Needs Review":
        return "Needs review: " + "; ".join(f["problems"]) + "."
    parts = []
    if decision["team"] == "Service":
        parts.append("Service owns this lead because of an unsolved ticket: " + "; ".join(f["serious_tickets"]) + ".")
        parts.append(f"Where the customer stands: {decision['base_stage']}. " + _stage_sentence(f, decision, settings))
        parts.append(f"After the ticket closes the lead goes to {decision['would_be_team']}.")
    else:
        parts.append(_stage_sentence(f, decision, settings))
    if decision["team"] in ("Inside Sales", "Enterprise Sales"):
        big = f["employees"] is not None and f["employees"] >= settings["sales"]["enterprise_employees"]
        parts.append(("Enterprise Sales: " + (f"{f['employees']} employees." if big else
                      f"open deal of {f['largest_open_amount']:,.0f}.")) if decision["team"] == "Enterprise Sales"
                     else "Inside Sales: smaller company and deal.")
    if f["unsolved_medium"] and decision["base_stage"] == "Renewal Due" and decision["team"] != "Service":
        parts.append("An unsolved Medium ticket raises the priority.")
    other = f["unsolved_tickets"] - len(f["serious_tickets"])
    if other > 0:
        parts.append(f"Also {other} unsolved ticket(s) that are not serious.")
    if f["recent_closed_serious"]:
        parts.append("A High ticket was closed recently: check satisfaction first.")
    if f["is_customer"] and f["recent_demo"]:
        parts.append("Recent demo request: possible upsell.")
    if decision["base_stage"] == "Churned" and f["recent_signal"]:
        parts.append(f"Active again: {f['recent_signal']} (last {settings['win_back']['signal_days']} days). "
                     f"Lifetime value {f['lifetime_value'] or 0:,.0f}.")
    elif decision["base_stage"] == "Churned":
        parts.append(f"Lifetime value {f['lifetime_value'] or 0:,.0f}.")
    if decision["info"].get("past_win_back"):
        parts.append(f"Past the {settings['win_back']['max_days']}-day Win-back period: "
                     "Marketing Nurture keeps in touch by email.")
    return " ".join(parts)


def route_all(facts, settings, today):
    """Stage, team, priority and reason for every lead. One row per lead."""
    rows = []
    for f in facts:
        d = decide(f, settings, today)
        renewal = d["base_stage"] in ("Renewal Due", "Renewal Overdue")
        rows.append({
            "lead_id": f["lead_id"], "name": f["name"], "stage": d["stage"], "team": d["team"],
            "priority": priority_of(f, d, settings), "reason": reason_of(f, d, settings),
            "score": f["score"], "rule": d["rule"], "is_customer": f["is_customer"],
            "renewal_due": f["latest_contract_end"] if renewal else None,
            "contract_end": f["latest_contract_end"], "owner": f["owner"], "lifetime_value": f["lifetime_value"],
        })
    return pd.DataFrame(rows)
