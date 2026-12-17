-- Part C: five questions, answered from the curated tables.
-- Every query reads one run. Change the date in the `run` line to look at another day.
-- Run all five and write the results with:  python src/run_sql.py  (full tables: sql/analytics_results.md)
-- The results below each query are for run 2026-11-16, rule_version v0.

-- =====================================================================================================
-- Q1. How many leads are in each stage?
-- A lead held by Service still shows its real stage, so we also show how many of them Service holds.
-- =====================================================================================================
WITH run AS (SELECT '2026-11-16' AS run_date)
SELECT r.stage,
       COUNT(*)                                        AS leads,
       SUM(CASE WHEN r.team = 'Service' THEN 1 ELSE 0 END) AS held_by_service
FROM lead_routing AS r
JOIN run ON r.run_date = run.run_date
GROUP BY r.stage
ORDER BY leads DESC, r.stage;
-- RESULT (240 leads). Number in brackets = held by Service.
--   Subscriber 88 | SQL 26 | Opportunity 23 | Active Customer 18 (1) | Onboarding 16 (1) | Churned 14 (3)
--   MQL 13 | Disqualified 11 | Dormant 10 | Renewal Due 10 (2) | Lost 7 | Renewal Overdue 4

-- =====================================================================================================
-- Q2. Workload per team and priority.
-- CASE WHEN turns each priority into its own column, so one row shows one team's whole queue.
-- =====================================================================================================
WITH run AS (SELECT '2026-11-16' AS run_date)
SELECT r.team,
       SUM(CASE WHEN r.priority = 'High'   THEN 1 ELSE 0 END) AS high,
       SUM(CASE WHEN r.priority = 'Medium' THEN 1 ELSE 0 END) AS medium,
       SUM(CASE WHEN r.priority = 'Low'    THEN 1 ELSE 0 END) AS low,
       COUNT(*)                                               AS total
FROM lead_routing AS r
JOIN run ON r.run_date = run.run_date
GROUP BY r.team
ORDER BY total DESC, r.team;
-- RESULT (High / Medium / Low = total). All priorities: High 54, Medium 40, Low 146.
--   Marketing Nurture 0/0/108 = 108       Inside Sales 26/8/0 = 34          Account Management 0/0/17 = 17
--   Customer Success (Onboarding) 0/15/0 = 15                               Enterprise Sales 10/5/0 = 15
--   Renewals 9/3/0 = 12                   No Action 0/0/11 = 11             Win-back 2/9/0 = 11
--   Reactivation 0/0/10 = 10              Service 7/0/0 = 7                 Needs Review: empty (no row)

-- =====================================================================================================
-- Q3. Customer lifetime value of the customers who are in their renewal window.
-- Renewal window = stage 'Renewal Due' (including those Service holds for a ticket).
-- Lifetime value = the sum of all the customer's orders so far (we have no margin or cost data).
-- =====================================================================================================
WITH run AS (SELECT '2026-11-16' AS run_date),
value AS (
    SELECT o.lead_id, SUM(o.amount) AS lifetime_value, COUNT(*) AS orders
    FROM clean_orders AS o
    JOIN run ON o.run_date = run.run_date
    GROUP BY o.lead_id
)
SELECT r.lead_id, r.name, r.team, r.priority,
       r.renewal_due                                              AS contract_ends,
       CAST(julianday(r.renewal_due) - julianday(run.run_date) AS INTEGER) AS days_left,
       v.orders, v.lifetime_value,
       SUM(v.lifetime_value) OVER ()                              AS total_in_window
FROM lead_routing AS r
JOIN run   ON r.run_date = run.run_date
JOIN value AS v ON v.lead_id = r.lead_id
WHERE r.stage = 'Renewal Due'
ORDER BY v.lifetime_value DESC, r.lead_id;
-- RESULT: 10 customers, total lifetime value 406,000.
--   L0019 120,000 (Renewals, 39 days left) | L0021 60,000 (49) | L0031 60,000 (48) | L0139 60,000 (Service, 29)
--   L0175 60,000 (Service, 12) | L0093 12,000 (7) | L0121 12,000 (7) | L0138 12,000 (8) | L0066 5,000 (6) | L0174 5,000 (11)

-- =====================================================================================================
-- Q4. Which lead source has the best share of SQL-or-better leads?
-- SQL-or-better = stage SQL or Opportunity, or already a customer. Share = such leads / all leads of the source.
-- Each source has only about 30 leads, so the sample size is shown: small differences can be noise.
-- =====================================================================================================
WITH run AS (SELECT '2026-11-16' AS run_date)
SELECT c.source,
       COUNT(*)                                                         AS leads,
       SUM(CASE WHEN r.stage IN ('SQL', 'Opportunity') OR r.is_customer = 1 THEN 1 ELSE 0 END) AS sql_or_better,
       ROUND(100.0 * SUM(CASE WHEN r.stage IN ('SQL', 'Opportunity') OR r.is_customer = 1 THEN 1 ELSE 0 END)
             / COUNT(*), 1)                                             AS share_pct,
       RANK() OVER (ORDER BY 1.0 * SUM(CASE WHEN r.stage IN ('SQL', 'Opportunity') OR r.is_customer = 1 THEN 1 ELSE 0 END)
                    / COUNT(*) DESC)                                    AS rank
FROM lead_routing AS r
JOIN run ON r.run_date = run.run_date
JOIN clean_leads AS c ON c.lead_id = r.lead_id AND c.run_date = r.run_date
GROUP BY c.source
ORDER BY share_pct DESC, c.source;
-- RESULT: Paid Search is best, 55.9% (19 of 34 leads).
--   1 Paid Search 55.9% (19/34) | 2 Trade Show 53.3% (16/30) | 3 Referral 50.0% (17/34) | 4 Website 47.5% (19/40)
--   5 Webinar 44.1% (15/34) | 6 Outbound 37.5% (12/32) | 7 Partner 36.1% (13/36)
--   About 30 to 40 leads per source: a gap of a few leads can be noise.

-- =====================================================================================================
-- Q5. Customers with a High-severity ticket that is still unsolved, ranked by customer value.
-- Unsolved = status is not Closed (Open, Pending or Escalated). Value = sum of all their orders.
-- =====================================================================================================
WITH run AS (SELECT '2026-11-16' AS run_date),
value AS (
    SELECT o.lead_id, SUM(o.amount) AS lifetime_value
    FROM clean_orders AS o JOIN run ON o.run_date = run.run_date
    GROUP BY o.lead_id
)
SELECT RANK() OVER (ORDER BY v.lifetime_value DESC)  AS value_rank,
       r.lead_id, r.name, v.lifetime_value,
       t.ticket_id, t.status AS ticket_status, t.opened_date,
       r.stage, r.team
FROM clean_tickets AS t
JOIN run ON t.run_date = run.run_date
JOIN lead_routing AS r ON r.lead_id = t.lead_id AND r.run_date = t.run_date
JOIN value        AS v ON v.lead_id = t.lead_id
WHERE t.severity = 'High' AND t.status <> 'Closed'
ORDER BY v.lifetime_value DESC, t.ticket_id;
-- RESULT: 7 customers, all held by Service.
--   1 L0118 120,000 T00042 Open (Onboarding) | 2 L0139 60,000 T00053 Escalated (Renewal Due)
--   2 L0175 60,000 T00065 Open (Renewal Due) | 4 L0228 24,000 T00079 Escalated (Churned)
--   5 L0133 12,000 T00049 Escalated (Churned) | 6 L0037 5,000 T00017 Open (Churned)
--   6 L0123 5,000 T00044 Open (Active Customer)
