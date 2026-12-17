"""Load settings.toml and check it before the pipeline uses it."""
import tomllib
from datetime import date
from pathlib import Path

DEFAULT_PATH = Path(__file__).resolve().parent.parent / "settings.toml"

# Every key the pipeline needs. If one is missing we stop at the start,
# not halfway through a run.
REQUIRED = {
    "paths": ["raw_dir", "database"],
    "score": ["full_weight_days", "half_weight_days", "points", "caps"],
    "thresholds": ["mql_score", "sql_score"],
    "renewal": ["big_amount", "mid_amount", "window_days_big", "window_days_mid",
                "window_days_small", "overdue_grace_days", "high_priority_days"],
    "onboarding": ["employees_mid", "employees_big", "days_small", "days_mid",
                   "days_big", "amount_mid", "amount_big"],
    "windows": ["recent_ticket_days", "recent_demo_days", "lost_recontact_days",
                "dormant_days"],
    "sales": ["enterprise_employees", "enterprise_deal_amount"],
    "win_back": ["signal_days", "signal_types", "max_days"],
    "bad_run": ["max_row_drop_pct"],
}
POINT_TYPES = ["demo_request", "meeting", "call", "form_submit", "web_visit", "email_open"]


def load_settings(path=DEFAULT_PATH, today=None):
    """Return the settings as a dict. `today` (a 'YYYY-MM-DD' string) overrides the file."""
    with open(path, "rb") as f:
        settings = tomllib.load(f)

    missing = []
    for top in ("rule_version", "today"):
        if top not in settings:
            missing.append(top)
    for section, keys in REQUIRED.items():
        for key in keys:
            if key not in settings.get(section, {}):
                missing.append(f"{section}.{key}")
    for point_type in POINT_TYPES:
        if point_type not in settings.get("score", {}).get("points", {}):
            missing.append(f"score.points.{point_type}")
    if missing:
        raise ValueError("settings.toml is missing: " + ", ".join(missing))

    # "today" becomes a real date. A bad value stops the run here.
    text = today if today is not None else settings["today"]
    try:
        settings["today"] = date.fromisoformat(text)
    except ValueError:
        raise ValueError(f"today must look like 2026-11-16, got {text!r}")
    return settings
