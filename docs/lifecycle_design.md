# Lifecycle design (Part A)

"Today" is 2026-11-16. Every number below is a starting value that lives in `settings.toml`. I would review them monthly.

## 1. Stages, entry conditions and owners

I first ask "is this lead a customer?" (at least one order). Customers and non-customers follow different rules, because a customer
must never be judged by a sales score. Inside each group the **first rule that matches wins**.

| # | Stage | Entry condition (from the extracts only) | Owner | Why this team |
|---|---|---|---|---|
| 1 | **Service** (overlay) | Any unsolved ticket (not Closed) that is High severity or Escalated | Service | A customer with a real problem should not get a sales or renewal call first. The stage column still shows where the customer really is. |
| 2 | Renewal Due | Customer, latest contract end is today or later and inside the renewal window: 90 days if the contract is 60,000 or more, 60 days if 24,000 or more, else 30 | Renewals | Bigger contracts need earlier contact. |
| 3 | Renewal Overdue | Latest contract ended 1 to 60 days ago | Renewals | Still recoverable. High priority. |
| 4 | Churned | Latest contract ended more than 60 days ago, no newer order | Win-back | Likely lost, needs a different message. High priority if they had a meeting, call, demo or form in the last 30 days; otherwise the biggest past customers come first. After 365 days with no such signal, Marketing Nurture (Low). |
| 5 | Onboarding | First order is within 30, 45 or 60 days (under 100, 100 to 499, 500 or more employees; order amount if employees are blank) | Customer Success (Onboarding) | New customers need help to start. |
| 6 | Active Customer | Any other customer | Account Management | Keep and grow. |
| 7 | Disqualified | Status is Disqualified | No Action | The rep decided not to pursue. |
| 8 | Opportunity | Has an open opportunity (Qualification, Proposal or Negotiation) | Inside Sales, or Enterprise Sales if 500+ employees or the largest open deal is 60,000+ | A real deal says more than web visits. |
| 9 | Lost | Status is Lost and no demo request or form in the last 30 days | Marketing Nurture | Keep warm, do not chase. |
| 10 | SQL | Demo request in the last 30 days, or score 60 or more, or the rep marked it Qualified | Inside or Enterprise Sales | Ready for a sales conversation. |
| 11 | Dormant | No activity for 90 days (or none) and created more than 90 days ago | Reactivation | Needs a restart message. |
| 12 | MQL | Score 30 to 59 | Marketing Nurture | Interested, not ready. |
| 13 | Subscriber | Everyone else | Marketing Nurture | New or quiet. |
| 0 | **Needs Review** | Contradictory data (for example status Converted but no order, an unknown status, an unreadable order date) | Needs Review | A person must look. It never falls silently into Subscriber. |

The lead score gives points for activities (demo request 30, meeting 20, call 10, form 10, web visit 2 and email open 1, the last two capped at 10 points each),
at full value for 30 days, half until 90 days, then zero. The thresholds 30 and 60 are starting values, not yet tested against outcomes.

## 2. Precedence: when a lead fits more than one stage

Order of thinking: **problems first, then money, then sales.**
1. Contradictory data goes to Needs Review.
2. A serious ticket goes to Service. Service keeps the lead, and the row carries the renewal deadline.
3. Customer rules (renewal, churn, onboarding) beat lead rules.
4. Among leads: Disqualified, then Opportunity, then Lost, then SQL, then Dormant, then MQL, then Subscriber.

Two real examples. `L0139` has an Escalated High ticket and its contract ends in 29 days: **Service** owns it, and when the ticket closes it moves to Renewals.
`L0138` has only a Pending Medium ticket and its contract ends in 8 days: **Renewals** owns it with High priority, because a Medium ticket raises priority but does not block.

## 3. Assumptions I had to make (full list in `decisions.md`)

| Assumption | Question for the business |
|---|---|
| Slash dates are day/month (51 of 94 can only be day/month, none can only be month/day) | Which date format does the CRM export? |
| A contract that ended up to 60 days ago is overdue, not lost. (With 30 days nobody in this data would be overdue.) | What is the real grace period? |
| Only a High or Escalated unsolved ticket takes a lead to Service. Medium raises priority only. | Should any other ticket block sales or renewal calls? |
| Renewal window grows with contract size (90, 60, 30 days) | How early does renewal work really start for each size? |
| Same cleaned email means the same person | Do people share emails like `info@company`? |
| Company employees roughly show how many people need training | Can we get licences bought? |
