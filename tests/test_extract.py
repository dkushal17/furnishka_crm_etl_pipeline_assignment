import sqlite3
import sys
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from extract import ExtractError, extract_all, load_raw, read_source  # noqa: E402

TICKETS_HEADER = "ticket_id,lead_id,opened_date,status,severity"


def write(folder, name, text):
    (folder / f"{name}.csv").write_text(text, encoding="utf-8")


def test_everything_is_read_as_text_and_blanks_stay_blank(tmp_path):
    # "007" must not become 7, and the blank status must stay '' (not NaN).
    write(tmp_path, "tickets", f"{TICKETS_HEADER}\n007,L1,2026-01-01,,High\n")
    df = read_source("tickets", tmp_path)
    assert df.loc[0, "ticket_id"] == "007"
    assert df.loc[0, "status"] == ""


def test_missing_file_stops(tmp_path):
    with pytest.raises(ExtractError, match="file not found"):
        read_source("tickets", tmp_path)


def test_empty_file_stops(tmp_path):
    write(tmp_path, "tickets", "")
    with pytest.raises(ExtractError, match="file is empty"):
        read_source("tickets", tmp_path)


def test_header_only_file_stops(tmp_path):
    write(tmp_path, "tickets", TICKETS_HEADER + "\n")
    with pytest.raises(ExtractError, match="no rows"):
        read_source("tickets", tmp_path)


def test_missing_column_is_named(tmp_path):
    write(tmp_path, "tickets", "ticket_id,lead_id,opened_date,status\nT1,L1,2026-01-01,Open\n")
    with pytest.raises(ExtractError, match="severity"):
        read_source("tickets", tmp_path)


def test_extra_column_is_ignored(tmp_path):
    write(tmp_path, "tickets", TICKETS_HEADER + ",note\nT1,L1,2026-01-01,Open,High,hi\n")
    df = read_source("tickets", tmp_path)
    assert "note" not in df.columns
    assert len(df) == 1


def test_real_files_have_the_profiled_row_counts():
    frames = extract_all(ROOT / "data" / "raw")
    counts = {name: len(df) for name, df in frames.items()}
    assert counts == {"leads": 259, "activities": 963, "opportunities": 99,
                      "orders": 68, "tickets": 82}


def test_loading_twice_for_the_same_date_does_not_duplicate():
    conn = sqlite3.connect(":memory:")
    frames = extract_all(ROOT / "data" / "raw")
    load_raw(conn, frames, "2026-11-16")
    load_raw(conn, frames, "2026-11-16")
    assert conn.execute("SELECT COUNT(*) FROM raw_leads").fetchone()[0] == 259


def test_a_different_date_is_kept_as_history():
    conn = sqlite3.connect(":memory:")
    frames = extract_all(ROOT / "data" / "raw")
    load_raw(conn, frames, "2026-11-16")
    load_raw(conn, frames, "2026-11-17")
    assert conn.execute("SELECT COUNT(*) FROM raw_leads").fetchone()[0] == 518


def test_repeated_activity_row_is_kept_in_raw():
    # Raw keeps repeats so rows delivered can be proved later. A00586 appears twice.
    frames = extract_all(ROOT / "data" / "raw")
    assert (frames["activities"]["activity_id"] == "A00586").sum() == 2
