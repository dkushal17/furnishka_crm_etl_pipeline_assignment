# CRM Lifecycle ETL

A nightly pipeline that cleans five CRM extracts, works out where each lead is in the customer lifecycle, and gives every lead
one stage, one team, a priority and a readable reason. It saves relational tables and one work-queue file per team.

**Stack:** Python (needs 3.11+ for `tomllib`; tested on 3.14), pandas 3.1.2, SQLite (built into Python), pytest 9.2.0. No credentials or paid services.

## Set up
```bash
python -m venv .venv
.venv\Scripts\activate          # Windows.  On Mac or Linux: source .venv/bin/activate
pip install -r requirements.txt
```

## Run
```bash
python src/pipeline.py --today 2026-11-16     # the whole pipeline. "Today" is a parameter, never the system clock.
python src/run_sql.py                         # the five SQL answers -> sql/analytics_results.md
python -m pytest                              # all tests
```
Running the pipeline twice for the same date gives identical tables and files (idempotent).
The exit code is 0 when the run is good and 1 when it was stopped as a bad run (see `output/pipeline.log` and the `run_log` table).

## What you get
| Path | Content |
|---|---|
| `output/queue_<team>.csv` | One work queue per team (11 files, empty teams included), sorted by priority |
| `output/rejects.csv` | Every record dropped (quarantined, merged into another lead, or an unusable child row), with its source row and a reason code |
| `output/data_quality_report.md` | Suspicious but kept records (for example a ticket dated before the lead was created, after an order): counts, level (note or warning) and examples. Never changes routing |
| `output/crm.db` | SQLite database: `raw_*`, `clean_*`, `lead_id_map`, `rejects`, `customer_facts`, `lead_routing`, `run_log` (not committed) |
| `sql/analytics.sql` and `sql/analytics_results.md` | Part C: the five questions and their results |
| `settings.toml` | Every threshold, weight and window, plus `rule_version` |

## Where to read more
- `docs/lifecycle_design.md`: Part A, the stages, owners, precedence and assumed rules.
- `docs/decisions.md`: the short version: every decision with its reason and trade-off, the assumptions with questions for the business, known gaps, and the nightly operations answer (Part D).
- `docs/data_model.md`: the three layers and the keys.

## Layout
```
settings.toml        all rule numbers        src/extract.py   read and check the files
src/settings.py      load settings           src/clean.py     clean dates, amounts, text
src/quality.py       quarantine, de-dupe, re-attach children, reconcile
src/logic.py         score, facts, routing, priority, reason
src/load.py          save tables             src/queues.py    queue files
src/pipeline.py      the whole run, run log, bad-run checks
tests/               pytest                  sql/             Part C
data/raw/            the five source files   output/          queues, rejects, database
```

## Data handling
The data is synthetic. Keep this repository **private**. No credentials are used or stored.
