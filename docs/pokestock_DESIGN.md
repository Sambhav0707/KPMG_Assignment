# DESIGN.md — Restock Command Center (Frontend Spec)

Single HTML page. Vanilla HTML/CSS/JS. No frameworks required; no build step. Follow this spec — deviations should be deliberate and justified in APPROACH.md.

## Design tokens

```css
:root {
  --poke-red:    #EE1515;  /* primary / alerts / header accent */
  --poke-dark:   #222224;  /* header bar, primary text */
  --poke-yellow: #FFCB05;  /* highlight, chosen-KPI accent */
  --poke-blue:   #3B4CCA;  /* links, interactive elements */
  --bg:          #F7F7FA;  /* page background */
  --card:        #FFFFFF;  /* card surface */
  --ok:          #2E9E5B;  /* good status */
  --warn:        #E8A317;  /* warning status */
  --bad:         #D64545;  /* critical status */
  --muted:       #6B6B76;  /* secondary text */
}
```

Typography: system stack — `-apple-system, "Segoe UI", Roboto, Helvetica, Arial, sans-serif`. KPI values 32–40px bold; labels 12–13px uppercase, letter-spaced, muted; body 14–15px.

## Layout

1. **Header bar** — full-width, `--poke-dark` background, white text. Left: title "Restock Command Center". Right: a small data-freshness stamp (e.g. "data through 2026-06-29") fetched from the API. A 3px `--poke-red` bottom border on the bar.
2. **KPI row** — the 5 KPI cards in a responsive grid: 5 across on desktop (≥1100px), 2–3 per row on tablet, stacked on mobile. Cards: `--card` background, 12px radius, subtle shadow (`0 1px 3px rgba(0,0,0,.08)`), 20px padding.
3. **Flagged accounts table** — below the KPI row: top flagged customers with columns *customer_id, suspicion score, units captured, primary reason*. Rows sortable by score (a click-to-sort on that column is enough). Score cell colored by severity using the status colors.
4. **Footer strip** — muted, small: data period covered + row counts ingested.

## KPI card anatomy

Each card, top to bottom:
- 4px status stripe across the card top: `--ok` / `--warn` / `--bad`, chosen by a threshold you define per KPI (state thresholds in APPROACH.md)
- Label (uppercase, muted)
- Value (large, `--poke-dark`)
- One line of context beneath (muted, 12px) — e.g. a comparison, a denominator, or a trend hint. Never a bare number with no context.

The two KPIs you chose (vs. the three mandated) get a 2px `--poke-yellow` left border so reviewers can spot them instantly.

## Behavior

- All numbers fetched from your API on page load (`fetch`); no hardcoded values, no bundled JSON.
- A visible loading state per card (skeleton or "…") and a visible error state (card turns `--bad`-striped with a short message) if an endpoint fails — kill your API mid-demo and the page should degrade gracefully, not blank out.
- No external CSS/JS dependencies. One HTML file (inline style/script is fine).
