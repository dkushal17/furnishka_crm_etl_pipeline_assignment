# Data-quality report (run 2026-11-16)

These checks never change a row or a routing decision. A **warning** is a data problem to fix at the source; a **note** is explainable or expected.

| Check | Level | Count | Meaning | Examples |
|---|---|---|---|---|
| `created_date_after_order_and_ticket` | warning | 16 | tickets on 12 customers who bought and complained before their created_date: created_date is wrong for them | T00008, L0019, 2025-12-25, 2026-02-09, 2026-02-23<br>T00009, L0021, 2026-01-04, 2026-05-21, 2026-07-12<br>T00010, L0021, 2026-01-04, 2026-02-08, 2026-07-12 |
| `ticket_before_first_order` | note | 23 | tickets opened before the customer's first order | T00001, L0001, 2026-05-07, 2026-10-30, Closed<br>T00002, L0001, 2026-07-31, 2026-10-30, Closed<br>T00003, L0005, 2026-04-21, 2026-08-11, Closed |
| `order_before_lead_created` | note | 35 | customers whose first order is before created_date (customer rules never use created_date) |  |
| `ambiguous_date_reads_month_day` | warning | 0 | ambiguous slash dates that only make sense as month/day (expected 0). All results: {'only_day_month': 17, 'only_month_day': 0, 'both': 11, 'neither': 1} |  |
