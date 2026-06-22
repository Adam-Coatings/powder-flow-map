# Creative Coatings — Plant Knowledge (Working Bible)

**Doc version:** v1 · 2026-06-22
**Data status:** Core = a **one-time proof snapshot (~Wed mid-June 2026)** that proves the Plateshop database can be mapped into Supabase. It is **NOT yet the live nightly mirror.** The current build is the **intake harness + this knowledge layer**, so that any agent absorbing a *fresh nightly snapshot* understands the plant instantly.
**Scope:** Operational plant knowledge only. Strategic/financial positioning is maintained separately and intentionally excluded here.

> **How to use this file:** Read it first, every session. It is the Rosetta Stone for the Core data — what the tables mean, how the plant actually runs, which numbers are real vs. capture artifacts, and what to sanity-check on each new snapshot before trusting anything.

---

## 0. Nightly orientation — run these calibration checks first

Before any analysis on a fresh snapshot, confirm it's sane. These ranges are operator-confirmed truth; if the snapshot disagrees, suspect the **capture**, not reality.

| Check | Expected (operator truth) | If it fails |
|---|---|---|
| Supabase MCP connectivity | `axcmilxpxiqbfqskyfxe` ("Core") reachable | Stop; flag connectivity |
| Dual-coat share (ECOAT+POWDER) | **~72% by pieces/volume** (was sub-60%, climbing) | Recheck route logic / snapshot completeness |
| Masking recent flow share (last 8–12 mo) | **trending to 40–55% of throughput** | If log shows single digits → known capture gap (#1 item) |
| Customer concentration | **~58 active; 17 = 90% rev; top 7–8 = ~80% of that** | Recheck customer normalization (Grede/Mancor splits) |
| Row counts vs. prior snapshot | Monotonic growth on event/lot tables | Drop = load failure; investigate harness |
| Impossible-order routes | small but present (logging noise) | Spike = capture regression |

---

## 1. The business in one screen

- **What:** Family-owned e-coat + powder coating job shop, Fort Wayne IN. Serves the **heavy-truck** market (Class 8 + tier suppliers).
- **The moat:** **Dual-coating** (e-coat *and* powder on the same part) — now **~72% of parts by volume**, up from sub-60%. This is the structural advantage and the volume engine.
- **Second moat:** **Masking absorption** — taking masked/labor-heavy work competitors refuse. Masking barely existed 24–30 months ago; it's now massive and growing.
- **Customer shape:** ~58 active customers (down from 200+ eight years ago, most of which were junk). **17 customers = 90% of revenue. The top 7–8 ≈ 80% of that** (~72% of total). The giants: **Grede, Mancor, MEC.**

---

## 2. Data architecture & invariants

**System of record:** **Plateshop** (Microsoft Access ERP, ~223MB `.accdb`). **Always read-only. Never written to.**

**Core:** Supabase / Postgres mirror of Plateshop. Project ref `axcmilxpxiqbfqskyfxe`. Reached via the Supabase MCP connector over HTTPS (read/query open; raw `:5432` bulk path is blocked from the analysis sandbox — irrelevant for queries).

**The pipeline being built:** Plateshop nightly dump → intake harness → Supabase snapshot → agents read snapshot + this bible → instant understanding. Today only the *proof snapshot* exists; the nightly harness + read-only service account are the active build.

**Invariants (non-negotiable):**
```
1. Plateshop is read-only. Never write back.
2. Control/job number is the unique shipping key. Duplicate control numbers
   across crates = SEPARATE rows. Never merge.
3. Floor identity = PartNumber + Customer (not job number).
4. Blank stays blank. Never infer or fill a missing value.
5. The traveler governs when it conflicts with the Part Master.
   Log the conflict; never silently overwrite.
6. Grede = 4 distinct plants. Mancor IN ≠ Mancor PA. Never merge entities.
7. Capture everything faithfully in v1; normalize/interpret in v2.
8. Prove the small thing before building the large thing.
9. New data comes from Core only. Legacy Excel masters are frozen grounding.
```

---

## 3. The Core mirror — schema map

Row counts as of the proof snapshot (~mid-June 2026). Treat as shape, not live truth.

| Table (`mirror.*`) | Rows | What it is |
|---|---:|---|
| `capture_events` | ~120,629 | **The plant flow tracker** (ShopActivity). Each row = a dept logging "done." |
| `order_part_lots` | ~165,709 | Lot-level order detail |
| `job_containers` | ~79,051 | Physical rack/container config — **best Core-native hunt for real tooling used** |
| `delivery_tickets` | ~41,416 | Shipping tickets |
| `orders` | ~17,820 | Orders |
| `jobs` | ~17,818 | Work orders |
| `parts` | ~4,308 | Lifetime part catalog (~1,888 active by the 18-month rule) |
| `customers` | ~221 | Raw customer list (needs normalization → ~58 real active) |
| `part_spec` | **~1,888** | **The decoupled spec library** (see §3a) |

**Span:** `capture_events` covers ~2020→2026 (5.5 yr, ~22.2M pieces in the proof snapshot; reconcile against the ~24.6M figure in the original handoff — calibration gap, noted).

**Not yet mirrored** (known gaps): `tblConformanceCertifications` (~399K), **`tblDeliveryTicketDetails` (~168K — holds shipped-piece counts; required before any yield/rework trace)**.

`live.scan_events` = 0 (scaffold for a future live floor-scan capture system).

### 3a. The part_spec library — the 5-month win

Plateshop's original sin: per-part spec was crammed into **two free-text memo blobs** (`tblParts.Finish` + `SpecialInstructions`) — data typed into a text box like an iMessage instead of into fields. A prior agent **decoupled both blobs into 18 structured columns** → `mirror.part_spec`, 1,888 active parts. This is the foundation everything else stands on.

| Field family | Coverage |
|---|---:|
| `color_code` (e.g. YN1117) | ~99% |
| `color_name` | ~89% |
| `powder_mil` (thickness) | ~88% |
| `packout` instructions | ~81% |
| e-coat spec | ~60% |
| `price_changes` (dated history) | ~56% |
| `mask_spec` (exact masking type) | ~19% |
| tooling geometry | ~8–24% (thin) |

---

## 4. The three departments

There are **exactly three** production departments. The first one goes by **three names** in the data — treat them as identical:

```
SP / MASK        =  "Small Parts" = "Prehang" = "Masking"   (one dept, three labels)
ECOAT
POWDER
```

Canonicalize `{MASKING, PREHANG, SMALL PARTS}` → **SP/MASK** everywhere.

---

## 5. The operating clock — line cadences

Confirmed against Core day-of-week (2026, post the January schedule change).

| Line | Days | Core receipts (2026) | Physics |
|---|---|---|---|
| **ECOAT** | Mon→Thu, **72 hr continuous** (6am Mon → 6am Thu), 2×12hr back-to-back shifts | Mon 1,747 · Tue 2,546 · Wed 2,012 · Thu 906 (tail) · **Fri ~0** | **One color. No changeovers.** Throughput monster; builds the buffer. |
| **POWDER** | Tue→Fri, 10 hr shifts, **trails e-coat by a day** | Mon 317 (stub) · Tue 916 · Wed 1,004 · Thu 995 · **Fri 1,041 (peak)** | Line is **97 min hang-to-unhang** (loaders lead unloaders). 10hr − 1hr breaks − ~1hr color changes ≈ **8 productive hr/day** |

**Coupling:** 73%+ of volume is dual-coat and **must e-coat before powder.** E-coat runs first and continuously (one color, near-unconstrained). Powder was deliberately **moved in January to trail e-coat by a day** so it always has parts to coat, then catches up Thu/Fri on e-coat's 72-hr batch — visible in the data (Mon stub → Fri peak).

**Constrained resource = the POWDER line** (color + tooling). E-coat = the buffer.

---

## 6. The flow model — ShopActivity / capture_events

`capture_events` is the **major plant flow tracker.** Each log = a department marking "done" at its computer; the part then moves to the next listed process. **Route varies per part.**

Route families (proof snapshot, distinct-stage collapsed, 14,371 jobs):

| Route | % of jobs | Note |
|---|---:|---|
| ECOAT only | 52% | e-coat commodity work |
| ECOAT → POWDER | 22% | the dual-coat engine |
| POWDER only | 17% | small, by design |
| ECOAT → SP/MASK → POWDER | ~1% | clean masked-dual route |
| SP/MASK → ECOAT → POWDER | ~0.5% | "small parts → e-coat → powder" |
| **POWDER → ECOAT** | ~3.6% | ⚠ impossible — pure mis-log |
| **ECOAT → POWDER → SP/MASK** | ~1% | ⚠ mask logged after coat — backwards |

**Two structural data-quality truths live here:**
1. **Missing steps.** Departments skip logging. Routes have gaps; ~5% of jobs show physically-impossible order (you can't powder before e-coat, or mask after coating). These are logging errors, not real routes.
2. **Masking is the blind spot.** SP/MASK barely appears in the flow log (~2–4% of jobs) against a real recent share that should be **40–55%**. The dept logs least and worst.

> The double-prep route (SP→EC→**SP**→PWD) is real but invisible in distinct-stage views; surfacing it needs a consecutive-dedup pass.

---

## 7. Scheduling axes & leverage

| Axis | Applies to | Notes |
|---|---|---|
| **Color** | **POWDER only** | E-coat is one color (liquid substrate primer) → no color changes on e-coat. All color scheduling is a powder problem. |
| **Tooling** | both, **two separate pools** | E-coat tooling and powder tooling are **never shared.** Scheduling contention = the **powder pool.** |
| **Masking feed** | SP/MASK → downstream | Routing only needs the binary "hits SP/MASK: yes/no." |

**The marquee prize (deferred until the live pipe exists):** Powder loses **~1 hr/day to color changes** (~4 hr/week, ~12% of productive time). Operator estimate: **20–30% recoverable** by sequencing the week's powder colors to minimize changeovers → **~+3–4% powder throughput at zero cost**, on the constrained line. Measurable off Core (`product_code` + timestamps on POWDER events). **Single checkpoint before trusting any savings number:** prove log-time ≈ true run-order (97-min line lag + batch logging distort sequence).

---

## 8. Domain decodes — the Rosetta Stone

- **`ProductCode` = the coating color/material code**, NOT a product type. Historically mislabeled. Example: **YN1117 = Medium Gloss Black.** ~99% covered → color is *not* a gap.
- **Memo blobs → `part_spec`.** `tblParts.Finish` + `SpecialInstructions` were unqueryable text boxes; now 18 structured columns. Always work from `part_spec`, not the raw memo.
- **Cross-reference decode** (inside the old blobs / `SpecialInstructions`):
  - `MERC###` = **our** customer part number
  - `VOLVO###` = the **end customer's** part number
  - `PRINT###` = **our** print/drawing number
  - same blob also carries **dated price-change history**
- **Masking *type* is never in the flow log** — and doesn't need to be. The *how* (silicone, die-cut, screws) lives in `part_spec.mask_spec`. Flow only needs the routing flag.
- **Tooling "Use Existing"** (≈99.8% of `parts.tooling`) is **not missing data** — it means **tribal knowledge** (the floor knows, it isn't written) **or a tool-flexible part** (runs on anything). The real tool name may not exist anywhere digital. Best Core-native source for what *actually* ran = `job_containers`. (+30% more tooling was just ordered; supply still short — tooling contention is real.)

---

## 9. Customer landscape

- **~58 active customers; 17 = 90% of revenue; top 7–8 ≈ 80% of that (~72% of total).** Long tail is thin.
- **The giants: Grede, Mancor, MEC.**
- **Grede = 4 distinct plants** (part availability is plant-specific; never merge):
  - Grede-Menomonee Falls — listid `8000023E-1628022938`
  - Grede LLC-New Castle — listid `80000178-1607359157`
  - Grede LLC-St. Cloud Foundry — listid `80000019-1582299591`
  - Grede Reedsburg — listid `80000429-1723136020`
- **Mancor IN ≠ Mancor PA** — hard-distinct entities.
- **Concentration = the masking moat, same parts:** Grede Reedsburg parts **23581491 + 23581495 ≈ 27% of YTD revenue** and **both are masked** (silicone & die-cut, Med Gloss Black / YN1117, share PRINT 23423795; part# = Volvo#). The biggest revenue concentration *is* the labor-heavy masked work.

---

## 10. Trends & calibration targets

| Trend | Then | Now | Use as |
|---|---|---|---|
| Dual-coat share | sub-60% | **~72% by volume** | snapshot sanity check |
| Masking | ~nonexistent 24–30 mo ago | **massive; recent flow share should reach 40–55%** | capture-gap detector |
| Active customers | 200+ (mostly junk) | **~58; 17 = 90% rev** | normalization check |

---

## 11. Data-quality / capture backlog (top of list)

1. **Masking capture** — recent flow share should be **40–55%**; log shows single digits. Add the SP/MASK routing flag wherever it's skipped. (Type never needs logging.)
2. **Process routing add-ons** — missing intermediate steps so routes reconstruct cleanly.
3. **Impossible-order routes** — POWDER→ECOAT, mask-after-coat = mis-logs to flag/correct.
4. **Tooling capture** — "Use Existing" tribal knowledge → capture the real tool, likely via scan system + `job_containers`.
5. **UNKNOWN stage rows** — unparseable stage labels (~321 in snapshot).

---

## 12. Future tracks (not yet settled)

- **Live nightly harness** — the current mission: automated Plateshop dump → fresh Supabase snapshot + read-only service account. Gates every "live" analysis.
- **Powder color-change / sequencing analysis** — §7 prize; runs once the pipe is live and the run-order fidelity check passes.
- **Tooling-per-part discovery** — powder pool only; likely a *capture* problem; start at `job_containers`.
- **Flow-log integrity cleanup** — §11 items; gates cross-stage yield/rework tracing (also needs `tblDeliveryTicketDetails`).
- **Quoting audit (separate track):** F-069 worksheet logic. Key truths: the **labor rate varies by time AND customer** — audit each quote at the rate in effect when quoted (not a single constant). The **8,640 constant = the powder line's linear feet.** The ~82 F-069 quote workbooks live in **OneDrive** (`Part Database/Quote Worksheets` + `Part Quote Logs`) — **not reachable via the Google Drive connector**; need a zip upload when this track activates.
- **State-change capture (Block 1.5):** nightly diff of state tables (orders/jobs/parts) → "what moved." `capture_events` is already self-historied and doesn't need it.

---

## 13. Provenance

Built from the grounding session of 2026-06-22 (analysis seat), where the operating model was corrected and verified live against the proof snapshot. Supersedes scattered handoff notes for operational truth. Update this file whenever a new invariant, decode, or cadence is confirmed.
