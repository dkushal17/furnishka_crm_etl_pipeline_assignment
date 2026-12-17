import sys
from datetime import date
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from settings import load_settings  # noqa: E402


def test_real_file_loads_with_expected_values():
    s = load_settings()
    assert s["rule_version"] == "v0"
    assert s["today"] == date(2026, 11, 16)
    assert s["thresholds"]["sql_score"] == 60
    assert s["renewal"]["overdue_grace_days"] == 60


def test_today_parameter_overrides_the_file():
    assert load_settings(today="2026-12-01")["today"] == date(2026, 12, 1)


def test_bad_today_stops_with_clear_message():
    with pytest.raises(ValueError, match="today must look like"):
        load_settings(today="16/11/2026")


def test_missing_key_is_reported_by_name(tmp_path):
    text = (Path(__file__).resolve().parent.parent / "settings.toml").read_text()
    broken = tmp_path / "broken.toml"
    broken.write_text(text.replace("sql_score = 60", ""))
    with pytest.raises(ValueError, match="thresholds.sql_score"):
        load_settings(broken)


def test_thresholds_make_sense():
    # Guards against a typo such as SQL below MQL.
    s = load_settings()
    assert s["thresholds"]["mql_score"] < s["thresholds"]["sql_score"]
    assert s["renewal"]["mid_amount"] < s["renewal"]["big_amount"]
    assert s["score"]["full_weight_days"] < s["score"]["half_weight_days"]
