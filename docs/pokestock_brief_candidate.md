# Take-Home Assignment: Restock Command Center — Indigo League Distribution Co.

**Duration:** 3 days from receipt of this brief
**Attachments:** `pokestock_events.csv` (60 days of event data) · `DESIGN.md` (frontend specification)

---

## Background

You have joined Indigo League Distribution Co., a fictional national distributor of Pokémon TCG products operating 8 retail stores and one online storefront.

Six weeks ago, a newly released set — *Crimson Ember* — saw an unexpected surge in popularity. Since then, the business has faced a sustained supply crisis: shelves empty within hours of each restock, genuine collectors unable to purchase, and store managers escalating stock requests daily. Transaction data shows a recurring pattern of buyers appearing within minutes of inventory arrivals, and leadership suspects an organized reselling operation is capturing a significant share of supply — a situation closely mirroring what the trading card industry experienced during the 2021 demand surge.

Leadership has commissioned a **Restock Command Center**: a system that identifies inorganic buying activity, establishes what customer demand actually is, and communicates its findings in a form the business can trust and act on. You are responsible for building it.

You are provided with 60 days of raw event data. Treat it as you would a genuine production export.

## The data

`pokestock_events.csv` — one row per event:

| column | notes |
|---|---|
| event_id | unique event identifier |
| event_type | `sale`, `restock`, or `return` |
| timestamp | event datetime |
| store_id / city / region | S01–S08 physical, WEB online |
| channel | in_store / online |
| product_id / product_name | 12 SKUs |
| qty / unit_price | units and price per unit |
| customer_id | buyer (empty for restock events) |

---

## The four objectives

The assignment consists of **two data science objectives** (technically demanding; no method is prescribed — your formulation of the problem is the primary deliverable) and **two AI objectives** (basic to intermediate in implementation; evaluated on design judgment and discipline). Document your reasoning for each in `APPROACH.md` (see Deliverables).

### Objective 1 (Data Science) — Reseller Detection
Build a system that assigns each customer a **suspicion score** and produces a list of flagged accounts, exposed via API, with stated per-account reasoning.

No labels are provided; you must define operationally what constitutes reseller behavior. Note the following constraint from our compliance team: several of our highest-spending customers are legitimate, long-standing collectors. **A false accusation against a loyal customer is considered a more serious error than a missed reseller.** Your design should reflect this asymmetry.

### Objective 2 (Data Science) — True Demand Estimation
Internal reporting currently treats recorded sales as a proxy for demand. Store managers maintain that this materially misrepresents actual customer demand, though the discrepancy has not been quantified.

Produce a **corrected demand estimate** — per product, and at store level for at least the high-demand products — reflecting what customers actually sought to purchase rather than what the data happened to record. Your APPROACH.md must identify why raw sales are an unreliable demand signal in this dataset and explain how your correction addresses each issue you identify.

### Objective 3 (AI) — Grounded Flag Briefing
Build `GET /ai/flag-briefing/{customer_id}` — for any customer assessed by your Objective 1 system, generate a plain-language briefing for the compliance reviewer explaining why the account was flagged (or why it was cleared), suitable for inclusion in a review case file.

A strict requirement applies: **every figure and every behavioral claim in the briefing must be a real value or pattern produced by your system** — grounded in that customer's actual transaction statistics and your computed evidence. A briefing containing any invented or unverifiable statement is considered a failed feature.

The design philosophy behind this objective is stated explicitly, as it informs the next one: *the role of AI in this system is to translate the system's findings and data into language its users can trust and act on — augmenting their judgment rather than replacing it, and never asserting beyond what the data supports.*

### Objective 4 (AI) — Your Proposed Feature
Design and build one additional AI-powered feature that is consistent with the same philosophy and adds genuine usability for the system's actual users (operations leadership, store managers, or the compliance reviewer). Present the proposal in one paragraph in APPROACH.md before implementation. The selection of the feature is evaluated alongside its execution.

---

## Platform requirements

- **Database:** PostgreSQL or MySQL. Ingest the CSV into a properly designed schema; all endpoints must query the database, not the CSV.
- **Connection pooling:** configure an explicit connection pool. Document the pool size and rationale in APPROACH.md. During the review session, KPI endpoints will be tested with approximately 50 concurrent requests; per-request connection creation or pool exhaustion will be immediately apparent.
- **API:** FastAPI is preferred, though an equivalent framework is acceptable. Apply proper input validation and appropriate error responses throughout. Minimum surface: flagged accounts, per-customer flag detail, corrected demand, the AI endpoints, and the KPI endpoints below.
- **Frontend:** a single HTML page (vanilla HTML/CSS/JS; no framework required) implementing the provided `DESIGN.md`. All figures must be fetched from your API at runtime; hardcoded values are not acceptable. The page displays **5 KPIs**:
  - Required: **Genuine Demand Fulfillment Rate**, **Stockout Days (current period)**, **% of Units Captured by Flagged Buyers**
  - Selected by you: **2 additional KPIs** you consider most valuable to leadership, with justification in APPROACH.md.

## Deliverables

- A GitHub repository containing: source code, a one-command database seed script, and a README with setup instructions verified to work on a clean machine
- `APPROACH.md` — maximum 2 pages: your approach to each objective (reasoning, not a code walkthrough), your 2 selected KPIs with justification, and your Objective 4 proposal
- The HTML dashboard implemented per DESIGN.md

## Working guidelines

- AI coding tools are permitted without restriction. During the review session you will walk through the system and be expected to justify every decision in it; ensure you fully understand what you submit.
- Priority order: Objective 1 → 2 → 3 → 4. A rigorous, well-reasoned solution to the first two objectives will be evaluated more favorably than a superficial attempt at all four. This is a deliberate evaluation criterion, not a formality.
- Do not extend the frontend beyond the specification; additional pages will not be reviewed.

## Review process

A 45-minute review session: you will present APPROACH.md and demonstrate the running system, the endpoints will be tested under concurrent load, and you will be asked to extend part of the system live. There will be no unrelated algorithm exercises — the session focuses entirely on your submission.

We look forward to reviewing your work.
