# Part C: results (run 2026-11-16)

Produced by `python src/run_sql.py`. Queries are in `analytics.sql`.


## Q1. How many leads are in each stage?

| stage | leads | held_by_service |
|---|---|---|
| Subscriber | 88 | 0 |
| SQL | 26 | 0 |
| Opportunity | 23 | 0 |
| Active Customer | 18 | 1 |
| Onboarding | 16 | 1 |
| Churned | 14 | 3 |
| MQL | 13 | 0 |
| Disqualified | 11 | 0 |
| Dormant | 10 | 0 |
| Renewal Due | 10 | 2 |
| Lost | 7 | 0 |
| Renewal Overdue | 4 | 0 |

## Q2. Workload per team and priority.

| team | high | medium | low | total |
|---|---|---|---|---|
| Marketing Nurture | 0 | 0 | 108 | 108 |
| Inside Sales | 26 | 8 | 0 | 34 |
| Account Management | 0 | 0 | 17 | 17 |
| Customer Success (Onboarding) | 0 | 15 | 0 | 15 |
| Enterprise Sales | 10 | 5 | 0 | 15 |
| Renewals | 9 | 3 | 0 | 12 |
| No Action | 0 | 0 | 11 | 11 |
| Win-back | 2 | 9 | 0 | 11 |
| Reactivation | 0 | 0 | 10 | 10 |
| Service | 7 | 0 | 0 | 7 |

## Q3. Customer lifetime value of the customers who are in their renewal window.

| lead_id | name | team | priority | contract_ends | days_left | orders | lifetime_value | total_in_window |
|---|---|---|---|---|---|---|---|---|
| L0019 | Lucas Khan | Renewals | Medium | 2026-12-25 | 39 | 1 | 120,000 | 406,000 |
| L0021 | Aarav Silva | Renewals | Medium | 2027-01-04 | 49 | 1 | 60,000 | 406,000 |
| L0031 | Chloe Kapoor | Renewals | Medium | 2027-01-03 | 48 | 1 | 60,000 | 406,000 |
| L0139 | Emma Singh | Service | High | 2026-12-15 | 29 | 1 | 60,000 | 406,000 |
| L0175 | Nina Mehta | Service | High | 2026-11-28 | 12 | 1 | 60,000 | 406,000 |
| L0093 | Kabir Patel | Renewals | High | 2026-11-23 | 7 | 1 | 12,000 | 406,000 |
| L0121 | Omar Singh | Renewals | High | 2026-11-23 | 7 | 1 | 12,000 | 406,000 |
| L0138 | Hana Sharma | Renewals | High | 2026-11-24 | 8 | 1 | 12,000 | 406,000 |
| L0066 | Zara Smith | Renewals | High | 2026-11-22 | 6 | 1 | 5,000 | 406,000 |
| L0174 | Omar Rossi | Renewals | High | 2026-11-27 | 11 | 1 | 5,000 | 406,000 |

## Q4. Which lead source has the best share of SQL-or-better leads?

| source | leads | sql_or_better | share_pct | rank |
|---|---|---|---|---|
| Paid Search | 34 | 19 | 55.9 | 1 |
| Trade Show | 30 | 16 | 53.3 | 2 |
| Referral | 34 | 17 | 50 | 3 |
| Website | 40 | 19 | 47.5 | 4 |
| Webinar | 34 | 15 | 44.1 | 5 |
| Outbound | 32 | 12 | 37.5 | 6 |
| Partner | 36 | 13 | 36.1 | 7 |

## Q5. Customers with a High-severity ticket that is still unsolved, ranked by customer value.

| value_rank | lead_id | name | lifetime_value | ticket_id | ticket_status | opened_date | stage | team |
|---|---|---|---|---|---|---|---|---|
| 1 | L0118 | Isha Kapoor | 120,000 | T00042 | Open | 2026-11-11 | Onboarding | Service |
| 2 | L0139 | Emma Singh | 60,000 | T00053 | Escalated | 2026-11-11 | Renewal Due | Service |
| 2 | L0175 | Nina Mehta | 60,000 | T00065 | Open | 2026-11-06 | Renewal Due | Service |
| 4 | L0228 | Hana Khan | 24,000 | T00079 | Escalated | 2026-11-11 | Churned | Service |
| 5 | L0133 | Rohan Brown | 12,000 | T00049 | Escalated | 2026-11-09 | Churned | Service |
| 6 | L0037 | Kabir Roy | 5,000 | T00017 | Open | 2026-11-09 | Churned | Service |
| 6 | L0123 | Dev Patel | 5,000 | T00044 | Open | 2026-11-14 | Active Customer | Service |
