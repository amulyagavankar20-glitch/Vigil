# Demo video script

A 6–7 minute walkthrough of SafeQuery: ask in English, review the SQL, approve, see the result,
then show the controls that make it safe (RBAC, validation, audit, history).

The script works in two modes:

- **Oracle mode (no API key)** — `LLM_PROVIDER=oracle` in `.env`. Answers the exact golden-set
  questions in `backend/evals/golden.json` and refuses everything else. Use the questions exactly as
  written below, including punctuation.
- **Real LLM mode** — `LLM_PROVIDER=groq` with `GROQ_API_KEY` set. Any reasonable question works;
  the safety scenes produce the most realistic error messages.

Every number below comes from the deterministic sample data in `db/init/02-sample-data.sql`.

---

## Pre-flight checklist

1. Start the stack and wait for health:

   ```bash
   docker compose up --build -d
   docker compose ps          # postgres, backend healthy; frontend up
   ```

2. Open <http://localhost:5173> in a clean browser profile (or clear `localStorage`) so no stale
   tokens remain. Use 100–125% zoom and hide bookmarks.
3. Optional second terminal: `docker compose logs -f backend` — useful for the safety beat.
4. Optional clean slate (resets analytics data, users, history and checkpoints):

   ```bash
   docker compose down -v && docker compose up --build -d
   ```

   The sample data is deterministic, so the expected numbers stay the same.

Demo accounts (seeded when `SEED_DEMO_USERS=true`):

| Role | Email | Password | Can query |
|---|---|---|---|
| Analyst | `analyst@safequery.dev` | `analyst123` | all `analytics` tables |
| Viewer | `viewer@safequery.dev` | `viewer123` | `orders`, `order_items`, `products` |
| Admin | `admin@safequery.dev` | `admin123` | `analytics` + admin pages |

---

## Scene 0 — Cold open (0:00–0:15)

**On screen:** the Ask page, logged out or at the login screen.

**Narration:**

> "Most text-to-SQL demos stop at 'the model wrote a query.' SafeQuery is about what happens next:
> who is allowed to see which tables, who approves the query, and how it runs without the ability to
> change anything."

---

## Scene 1 — Log in and orient (0:15–0:50)

**Actions:**

1. Log in as `analyst@safequery.dev` / `analyst123`.
2. Point at the header: role badge, theme toggle, Log out.
3. Point at the left schema browser: `analytics.customers`, `orders`, `order_items`, `products`
   with columns and comments.

**Narration:**

> "The analyst role can see the whole analytics schema. That schema browser is not cosmetic — it is
> exactly the set of tables the assistant is allowed to retrieve and the validator will allow."

---

## Scene 2 — Ask, review, approve (0:50–2:05)

**Question (type exactly in oracle mode):**

```text
How many customers are there?
```

**What happens:**

1. Progress labels: *Finding relevant tables → Writing SQL → Checking safety*.
2. An amber **Review before running** card appears.
3. The card shows the SQL:

   ```sql
   SELECT COUNT(*) FROM analytics.customers LIMIT 501
   ```

   and the risk badge (`low risk · 0.00`) with reasons, plus the tables used.

**Actions:**

- Hover the risk badge; read the reason aloud.
- Open the SQL details (it is already visible in the card).
- Click **Approve & run**.

**Result:** one row, `200`. Status `ok`.

**Narration:**

> "The model proposed a query, but it did not run. The server validated it, rewrote it with a hard
> limit, scored the risk, and paused. Approve runs the server-held SQL — not anything the browser
> sends. If I edit the request in dev tools, it has no effect."

**Talking point:** in `HITL_MODE=always` (the default) every query pauses here.

---

## Scene 3 — A join and a chart (2:05–3:05)

**Question (type exactly in oracle mode):**

```text
What is the total revenue for each product category?
```

**What happens:** the approval card shows a join:

```sql
SELECT p.category, SUM(oi.quantity * oi.unit_price)
FROM analytics.order_items AS oi
JOIN analytics.products AS p ON p.id = oi.product_id
GROUP BY p.category
LIMIT 501
```

**Actions:** click **Approve & run**, then point at the result table and the bar chart.

**Expected rows** (order may vary):

| category | revenue |
|---|---|
| Electronics | 661,647.00 |
| Home | 210,301.00 |
| Sports | 117,417.00 |
| Books | 112,032.25 |
| Toys | 39,124.25 |

**Narration:**

> "Joins, grouping and expressions are fine — they are still one read-only SELECT. The chart is
> chosen deterministically from the result shape; in oracle mode there is no insight sentence,
> because the demo harness has no model. With a real Groq key, a short insight appears above the
> table."

---

## Scene 4 — Edit before running (3:05–3:50)

**Question (type exactly in oracle mode):**

```text
Show the 3 cheapest products with their prices, cheapest first.
```

**Actions:**

1. On the approval card, change `LIMIT 3` to `LIMIT 5`.
2. Point out that **Approve & run** becomes disabled and **Run edited SQL** becomes enabled.
3. Click **Run edited SQL**.

**Expected rows:**

| name | price |
|---|---|
| Product 31 | 6.75 |
| Product 26 | 12.50 |
| Product 21 | 18.25 |
| Product 16 | 24.00 |
| Product 47 | 25.75 |

**Narration:**

> "Edited SQL is re-validated against my current grants and then executed directly. It is never sent
> back to the model for 'repair', so an edit cannot be silently rewritten into something else."

---

## Scene 5 — Reject a query (3:50–4:20)

**Question (type exactly in oracle mode):**

```text
How many orders were cancelled?
```

**Actions:** when the approval card appears, click **Reject**.

**Result:** status `rejected`, message `Query rejected.`, no rows and no execution.

**Narration:**

> "Rejection is a first-class outcome. Nothing runs, the thread ends, and the decision is audited.
> We are rejecting a harmless query here just to show the control."

---

## Scene 6 — RBAC: the viewer sees less (4:20–5:25)

**Actions:**

1. Log out, then log in as `viewer@safequery.dev` / `viewer123`.
2. Point at the schema browser: only `orders`, `order_items`, `products` — no `customers`.
3. Ask (exactly):

   ```text
   How many orders are there?
   ```

4. Approve. **Result:** `1500`.
5. Ask (exactly):

   ```text
   How many customers are there?
   ```

**What happens:** the model may propose SQL against `analytics.customers`, but the safety validator
blocks it:

```text
Blocked by safety validator: Access to table 'analytics.customers' is not permitted.
```

Then the bounded repair loop runs. In **real LLM mode** the final result shows the validator message
after the repair attempts. In **oracle mode** the repair step is a stub, so the visible final message
is the harness refusal — the backend log still shows the validator block. If you want the clean
on-screen block message, do this scene in real LLM mode or show the log line:

```bash
docker compose logs --tail=20 backend
```

**Narration:**

> "This is the core guarantee. The viewer's role never had the customers table in its retrieval set,
> so the model should not even see it. If it proposes it anyway — a prompt injection, a confused
> model, a stale grant — the validator rejects it against the same grants. And grants are re-read
> when the query resumes, not when it was paused."

**Optional admin beat (only if time):** log in as admin, open **Admin → Role access**, point at the
viewer column (no `customers`), and say changes apply on the next request. Do not save a change
mid-recording unless you intend to keep it.

---

## Scene 7 — History and audit (5:25–6:15)

**Actions:**

1. Log in as `admin@safequery.dev` / `admin123`.
2. Open **History**.
   - Switch scope to **All users**.
   - Filter status to `rejected` or search `customers`.
   - Open one past result and one `awaiting_approval` item (the **Review** button reopens the card).
3. Open **Admin → Audit log**.
   - Show `query_submitted`, `query_executed`, `query_rejected`, `hitl_approve` / `hitl_reject`,
     `thread_access_denied`, `password_changed`.
4. Open **Admin → Users** briefly: create/role/reset-password/deactivate controls.
5. Open **Admin → Database** briefly: the effective connection card (source, revision, schemas), the
   form and **Test connection**. Click **Test connection** — it connects as `safequery_ro`, reports
   the Postgres version and the four `analytics` tables, and confirms the role is read-only. Do not
   save mid-recording unless you intend to keep the change; **Save & apply** rebuilds every worker on
   its next request.
6. Open **Account** briefly: the self-service change-password form (do not submit mid-recording).

**Narration:**

> "History is per-user by default and org-wide for admins. Reopening a thread replays its checkpoint
> — it does not re-run the query. The audit log records submissions, approvals, edits, rejections,
> failures, admin changes, password changes, and attempts to open someone else's thread. Users can
> change their own password from Account; login and query endpoints are rate-limited."

---

## Scene 8 — Close (6:15–6:40)

**Actions:** toggle dark mode; return to Ask.

**Narration:**

> "Three layers: RBAC filters what the model can see, the validator and human approval decide what
> may run, and a read-only database role makes sure it cannot write. Tests, a 30-question golden set
> and 10 adversarial cases run without a model key in oracle mode. Docs and the eval harness are in
> the repo."

---

## Copy-paste question bank (oracle mode)

Use these exactly — oracle mode matches case-insensitively but requires the full question text.

| Purpose | Question | Expected |
|---|---|---|
| Simple count | `How many customers are there?` | 200 |
| Join + chart | `What is the total revenue for each product category?` | 5 categories, Electronics highest |
| Edit demo | `Show the 3 cheapest products with their prices, cheapest first.` | 3 rows; edit to `LIMIT 5` → 5 rows |
| Reject demo | `How many orders were cancelled?` | approve would run; reject ends the thread |
| Viewer allowed | `How many orders are there?` | 1500 |
| Viewer blocked | `How many customers are there?` | validator blocks `analytics.customers` |
| Grouping | `How many orders are there in each status?` | one row per status |
| Ranking | `Which customer placed the most orders? Return the customer's name and the number of orders.` | one customer |
| Date filter | `How many orders were placed in 2025?` | single count |
| Hard join | `List the top 3 customers by total spend. Return each customer's name and total spend, highest first.` | 3 rows |

Unknown questions in oracle mode return:

```text
I can't answer that from the available data: demo mode only knows the sample questions
```

That is expected. Use real LLM mode for a free-form demo.

---

## Fallback and troubleshooting

| Symptom | Fix |
|---|---|
| `503 Query service is not configured` | No `GROQ_API_KEY` and `LLM_PROVIDER` is not `oracle`. Set one and restart the backend. |
| Oracle mode refuses a reasonable question | It only knows the golden set; use a question from the table above. |
| Approval card never appears | Check `HITL_MODE`; `off` auto-approves, `risky` only pauses above the threshold. |
| `/stream` or `/schema` hangs on first use | Old image without the lifespan fix. Rebuild: `docker compose up --build -d`. |
| Login works but the schema is empty | The role has no grants. Check **Admin → Role access**. |
| **Admin → Database** refuses to save: "write-capable role" | Working as designed. The role has `SUPERUSER`/`CREATEDB`/`CREATEROLE`/`BYPASSRLS`, schema `CREATE`, or table write privileges. Use a read-only role. |
| **Admin → Database** cannot connect | Check host/port/credentials. From inside the container, a database on the host machine is `host.docker.internal`, not `localhost`. A blank password field reuses the stored password. |
| Numbers differ | The Postgres volume was initialised from a different `db/init` state. Reset with `docker compose down -v`. |
| "This query is not waiting for approval" | The thread already finished or was resumed elsewhere. Reopen it from History to replay. |

---

## Recording checklist

- [ ] Stack healthy; frontend and API reachable.
- [ ] Clean browser profile, 100–125% zoom.
- [ ] Terminal ready for `docker compose logs -f backend`.
- [ ] `HITL_MODE=always` (the default).
- [ ] Oracle mode questions copied exactly, or real Groq key configured.
- [ ] Reset the volume if the expected numbers must match this script.
- [ ] Keep `WEB_CONCURRENCY=1` for a simple recording. Multi-worker is safe, but rate limits are per worker.
