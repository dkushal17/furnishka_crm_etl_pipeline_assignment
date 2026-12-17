import shutil
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from pipeline import run  # noqa: E402
from settings import load_settings  # noqa: E402
from datetime import date  # noqa: E402

S = load_settings()


def test_two_dates_are_kept_side_by_side_so_stage_movement_can_be_queried(tmp_path):
    shutil.copytree(ROOT / "data" / "raw", tmp_path / "data" / "raw")
    assert run(S, date(2026, 11, 16), tmp_path)["status"] == "ok"
    assert run(S, date(2026, 11, 23), tmp_path)["status"] == "ok"      # a week later: contracts have moved on
    conn = sqlite3.connect(tmp_path / "output" / "crm.db")
    assert conn.execute("SELECT COUNT(*) FROM lead_routing").fetchone()[0] == 480
    moved = conn.execute("""SELECT a.lead_id, a.stage, b.stage FROM lead_routing a JOIN lead_routing b
                            ON a.lead_id = b.lead_id AND a.run_date = '2026-11-16' AND b.run_date = '2026-11-23'
                            WHERE a.stage <> b.stage""").fetchall()
    assert len(moved) > 0                                              # some leads changed stage in a week
    assert conn.execute("SELECT COUNT(*) FROM run_log WHERE status = 'ok'").fetchone()[0] == 2
