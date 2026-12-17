# Decisions and assumptions

Every threshold is a starting value, kept in `settings.toml`. I would review them monthly.

The stages and the routing table are in [lifecycle_design.md](lifecycle_design.md).

**Result on the data:** 259 leads gave 240 clean leads, 9 quarantined and 10 merged. There are 62 customers. Priority is High 54, Medium 40 and Low 146. All 43 dropped records are in `rejects.csv` with a reason.

## Key decisions

### Pipeline
| # | Decision | Why | Not chosen |
|---|---|---|---|
| D1 | Python, pandas and SQLite. Every file is read as text first | About 1,500 rows and a 6-hour time box, with nothing extra to install. Reading text means pandas cannot guess types | DuckDB, which is built for much bigger data |
| D2 | Three layers: raw (exact text copy), clean, curated | Every number traces back to a source row, so reconciliation is possible | One layer, which cannot prove nothing was dropped |
| D3, D19 | Idempotent: a run deletes and re-inserts only its own `run_date` rows, in **one** transaction covering all 14 tables and the log row | A re-run never duplicates rows, a crash rolls back, and other dates stay as history | Upsert (stale rows survive); wiping everything (loses history) |
| D4, D24 | `rule_version` is a label in the settings, stored on every row. `run_log` also stores a hash of the rule settings | A rule change gets a new label, so old rows keep the old one. Changed settings under an old label stop the run | A hash alone, which people cannot read |
| D5, D21 | Bad run = a missing or empty file, a missing column, a reconciliation mismatch, or a raw file with over 30% fewer rows than the last good run. A stopped run writes only its log row and exits with code 1 | A stale queue is better than a wrong one | Stopping on every change (false alarms); warning only (bad data reaches teams) |
| D6 | `run_id` = `run_date`. Business logic never reads the system clock | Rows are replaced by date, so a second id would never be used | A unique id per execution |
| D7 | All rule numbers in `settings.toml` (TOML) | Built into Python, allows comments, keeps rules as data | YAML (extra install), JSON (no comments) |
| D20 | One CSV per team, all 11 teams including empty ones, written to a temp file and then renamed. Sorted so the first row is the first call | A crash never leaves half a file, and a missing file never looks like an empty team | One big file with a team column |

### Data quality
| # | Decision | Why | Not chosen |
|---|---|---|---|
| D9 | Dates in three formats; slash dates read as **day/month** | 51 of 94 slash dates prove it and 0 contradict it. The 43 ambiguous ones are read as day/month and re-checked every night (D23) | pandas guessing on mixed formats |
| D10 | Amounts: check the shape, then strip `$` and `,` | A garbled value becomes a counted blank, never a wrong number | `to_numeric(errors="coerce")` (bad values vanish quietly) |
| D11 | Email, phone, country and status are cleaned and **flagged**, not rejected | One bad field must not lose a lead | Rejecting on a bad phone (loses 66 leads) |
| D12 | Quarantine a lead only if it has **no valid email and no valid phone** (9 leads) | A lead with one working contact can still be worked | Rejecting on any bad field |
| D13 | Duplicates = same cleaned valid email. Keep the earliest record, fill its blanks, map the rest (10 merged) | Children can follow the map to the kept lead | Matching on name (not reliable) |
| D14 | Child rows move to the kept lead. Unusable rows are rejected with **one** reason: duplicate row, lead rejected, orphan, unreadable or future-dated | Rows in = kept + rejected is checked for every file | Keeping orphans; deleting them silently |
| D24 | `rejects.csv` holds every dropped record, **including the 10 merged leads** (43 rows) | 259 raw leads = 240 clean + 19 in rejects: nothing disappears | Merges visible only inside the database |
| D23 | Suspicious but real records are **reported** in `output/data_quality_report.md`, never changed | For example, 16 tickets show `created_date` is wrong for 12 customers. Customer rules never use `created_date` | Rejecting them (would lose real complaints) |

### Lifecycle and routing
| # | Decision | Why | Not chosen |
|---|---|---|---|
| D15 | Score: demo 30, meeting 20, call 10, form 10, web visit 2, email open 1. Web visits and email opens are capped at 10 each. Full weight for 30 days, half up to 90 | Buying actions weigh more than clicks, and caps stop cheap clicks looking like intent | Tuning 30 and 60 to the data (no outcomes to tune against) |
| D16 | One set of facts per lead. Contradictions (for example Converted with no order) go to **Needs Review** | Never guess. A contradictory lead must not sit unnoticed in a normal queue | Routing it by the normal rules |
| D17 | **First matching rule wins:** Needs Review, then Service, then customer rules, then lead rules | Don't sell to someone who is stuck, protect paying customers, and trust a real deal over web visits | A table-driven rule engine (more to explain) |
| D18 | Priority: High stays rare. The reason is built from the same numbers as the rule | A label that is everywhere means nothing, and the reason can never disagree with the rule | Priority from the score alone |
| D25 | Win-back: **High** if a churned customer had a meeting, call, demo or form in 30 days. Sorted by **lifetime value** | A former customer reaching out is the best moment to call, and the biggest past customers come next | Counting email opens (would make High common) |
| D26 | Win-back keeps a churned customer for **365 days**, then Marketing Nurture (Low), unless they are active again | One contract length. 180 days would drop 8 of 14 churned customers, including the best ones | 90 or 180 days |
| D22 | Analytics: Service-held leads are counted under their real stage, and lifetime value is the sum of all orders | One definition of each number, used everywhere | Counting Service as a stage |

## Assumptions (each has a question for the business)
| # | Assumption | Question |
|---|---|---|
| 1 | An unsolved High or Escalated ticket goes to Service first | Should any other ticket block sales or renewal calls? |
| 2 | Low and Medium tickets do not block a renewal; Medium raises priority | Should Medium tickets go to Service near renewal? |
| 3 | After a ticket closes, the customer goes to Renewals if in the window | Should Renewals wait a few days after a complaint? |
| 4 | Bigger contracts need longer to renew (90 / 60 / 30 days at 60,000 and 24,000) | How long does renewal take for each size? |
| 5 | A contract that ended up to 60 days ago is overdue, not lost | What is the grace period? |
| 6 | No new order after that means churned | Can a renewal happen without appearing in `orders`? |
| 7 | A "recent" ticket was opened in the last 30 days | Can we get the ticket closed date? |
| 8 | Slash dates are day/month | Which date format does the CRM export? |
| 9 | All amounts are one currency | Is any order in another currency? |
| 10 | The same cleaned email means the same person | Do people share emails like `info@company`? |
| 11 | Company employees roughly show how many users need training | Can we get the number of licences bought? |
| 12 | Score weights and the thresholds 30 (MQL) and 60 (SQL) | How many leads should reach sales per week? |
| 13 | A future-dated activity is an error and is rejected | Can the CRM hold planned activities? |
| 14 | "Deal of 60,000 or more" means the largest open opportunity | Should several open deals be added together? |
| 15 | Contradictory data goes to Needs Review with Medium priority | Should it be High? Who owns that queue? |
| 16 | The latest contract decides renewal and the first order decides onboarding | Can a customer hold overlapping contracts? |
| 17 | `created_date` is not trusted for customers (35 ordered before it) | What does `created_date` actually record? |
| 18 | A recent demo request makes an SQL or Opportunity lead High | How many High leads can sales work each day? |
| 19 | Every activity is inbound (the lead started it), so activity before `created_date` is normal | Are calls and meetings logged inbound, outbound or both? |
| 20 | `orders.csv` is each customer's full order history | Is it the complete history, or only a recent window? |
| 21 | A meeting, call, demo or form shows a churned customer wants to talk; email opens do not | Which signals does Win-back trust? |
| 22 | A lost customer is worth a personal call for 365 days | How long is a lost customer worth a call? |

## Known gaps
- No usage, payment, satisfaction, ticket-closed-date or currency data.
- The score has no feedback. We don't know who later bought, so weights and thresholds are untested.
- Leads with no email cannot be de-duplicated.
- The 43 ambiguous slash dates may include a few month/day dates. The nightly check has found none so far.
- The 60-day overdue grace period was chosen partly so the rule has rows to test (30 days catches nobody).
- 54 of 240 leads are High (22%), and Marketing Nurture holds 45% of leads. Both may be too many.
- The Part C source ranking rests on about 34 leads per source, so it may be noise.
- Queue files are written just after the database commit. A crash in that instant leaves new tables and old files until the next run.
- The settings hash only covers `settings.toml`. A rule changed in code needs a new label by hand.
- **Every ticket in this data belongs to a customer** (81 of 81 clean tickets; the one orphan, `T00082`, belongs to a lead that is missing). The Service rule would also catch a non-customer, such as a trial user, with a serious ticket. If that happens in real data, I would make sure paying customers get priority in the Service queue.

## What I would do with more data
- **Ticket closed date and satisfaction:** to know a complaint was really solved.
- **Order status (paid, cancelled, refunded), payments, auto-renew flag:** to judge renewals and churn properly.
- **Product usage and licences:** a better onboarding and churn signal than employee count.
- **Which leads later bought:** to tune the score and the 30 and 60 thresholds.
- **Do-not-contact flag:** needed before any Nurture or Win-back email.
- **Status-change history and an account id:** for stage history and company-level matching.
- **Team capacity:** to set how many High leads a queue can hold.

## What I would do with more time
- Move the rules into a configuration table that the business can change, with a review step.
- Incremental loading (changed records only) once the files grow.
- Alerts on a high share of High leads or a non-empty Needs Review queue.

## Operations (Part D)
**Nightly run.** A scheduler (cron or Airflow) runs `python src/pipeline.py --today <date>` after the CRM export lands. Exit code 1 means the run stopped, and the scheduler alerts on it. The date is a parameter, so a failed night can be re-run and gives the same result.

**Detecting a bad run.** There are four layers, all tested:
1. The input gate checks each file and its columns.
2. Reconciliation checks every step.
3. The row-count check compares each file with the last good run.
4. `run_log` records every run with its status, reason and row counts.

A monitor can also alert if there is no `ok` row for today. A stopped run changes nothing, so yesterday's queues stay in place.

**Changing a rule without rewriting history** (SQL threshold 60 to 70):
1. Change `sql_score` in `settings.toml` and set `rule_version` to the next label, `v1` (`v0` is the submitted rules). No code changes. If the label is forgotten, the run stops.
2. Update the test that pins 60, and explain the change in the pull request.
3. New runs are stamped `v1`; earlier rows keep `v0`. Each run replaces only its own date.
4. To preview the effect, run on a copy of the database and compare stage counts.

**Stage movement.** Each date keeps its own rows, so joining `lead_routing` for two dates shows which leads changed stage (tested).
