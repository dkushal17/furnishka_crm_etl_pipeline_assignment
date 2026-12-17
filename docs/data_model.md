# Data model: three layers

```
 data/raw/*.csv
      |  read as text, check files and columns, copy exactly
      v
+------------------------------------------------------------------+
| RAW  (exact text copy, nothing fixed, nothing removed)           |
|  raw_leads  raw_activities  raw_opportunities  raw_orders        |
|  raw_tickets                                                     |
+------------------------------------------------------------------+
      |  fix values, quarantine, merge duplicates, re-attach children
      v
+------------------------------------------------------------------+
| CLEAN  (typed, fixed, de-duplicated)                             |
|  clean_leads  clean_activities  clean_opportunities              |
|  clean_orders  clean_tickets                                     |
|  lead_id_map   (duplicate id -> kept id)                         |
|  rejects       (every record dropped, with a reason code)        |
+------------------------------------------------------------------+
      |  score, build facts, route, set priority and reason
      v
+------------------------------------------------------------------+
| CURATED  (business answers, one row per lead per run)            |
|  lead_routing     (stage, team, priority, reason, score)         |
|  customer_facts   (contract end, first order, open tickets ...)  |
+------------------------------------------------------------------+
      |
      v
 output/queue_<team>.csv   output/rejects.csv   output/data_quality_report.md

 Side table:  run_log  (one row per execution: run_date, rule_version,
                        settings_hash, status, stop reason, row counts)
```

## Keys (what makes a row unique)

Every table carries `run_date`, which is also the run id. The clean and curated tables also carry `rule_version`, and
`run_date` is the first part of their primary key. So each nightly run keeps its own rows, and a re-run of the same date
replaces only that date's rows.

| Table | Key | Note |
|---|---|---|
| raw_* | `(run_date, source_row)`, not enforced | Raw may hold repeats (for example activity `A00586` twice). `source_row` is the line in the file, so each raw row can be traced |
| clean_leads | `(run_date, lead_id)` | One row per real person, after merging duplicates |
| lead_id_map | `(run_date, duplicate_id)` | Maps `L9004` -> `L0027`. Kept leads map to themselves |
| clean_activities | `(run_date, activity_id)` | After removing repeated rows |
| clean_opportunities | `(run_date, opp_id)` | |
| clean_orders | `(run_date, order_id)` | |
| clean_tickets | `(run_date, ticket_id)` | |
| rejects | `(run_date, source_table, source_row)` | Plus `source_id`, `reason_code` and `detail` |
| customer_facts | `(run_date, lead_id)` | |
| lead_routing | `(run_date, lead_id)` | One stage, one team per lead per run |
| run_log | `log_id` | One row per execution, including stopped runs |

## Links

`clean_leads.lead_id` 1 -- many `clean_activities`, `clean_opportunities`,
`clean_orders`, `clean_tickets` (all via `lead_id`, after re-pointing duplicates through `lead_id_map`).
