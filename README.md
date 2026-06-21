# Core — Plateshop Mirror (Block 1)

Nightly **read-only** mirror of the Plateshop ERP (`ps29_be.accdb`) into the Supabase
`Core` project (schemas `mirror.*`, `ref.*`, `ops.*`). Downstream products (flow board,
scheduler, scan, AI) bind to `mirror.*` — never to the Access file directly.

Full contract, invariants, and acceptance criteria: **`PRD_Plateshop_Mirror_v1`**.

## Loader — `plateshop_loader.py`

Reads the nightly read-only `ps29_be.accdb` and reloads `Core` (truncate + COPY,
all-or-nothing per run). **Never writes back to the `.accdb`.** Idempotent — safe to
re-run any time. Writes one QA receipt to `ops.mirror_load_log` per run.

### Runner prerequisites (Windows)
- Python 3.10+ **64-bit**, with the **64-bit** Microsoft Access Database Engine (ACE)
  ODBC driver installed (Python and driver bitness must match).
- `pip install -r requirements.txt`
- Direct Postgres egress to Supabase on **port 5432** (Session pooler — `COPY` needs a
  session; the 6543 transaction pooler will not work).

### Environment
- `ACCDB_PATH`  — filesystem path to the nightly `ps29_be.accdb`.
- `CORE_DB_URL` — Postgres **Session-pooler** URI, database password (not the API key):
  `postgresql://postgres.<ref>:<PASSWORD>@aws-1-us-east-1.pooler.supabase.com:5432/postgres?sslmode=require`
  URL-encode specials in the password (`#`→`%23`). **Never commit this** (see `.gitignore`).

### Run (manual operating model — no scheduler)
```
python plateshop_loader.py --dry-run   # extract + transform + QA, NO database writes
python plateshop_loader.py             # full truncate + COPY load into Core
```

### Acceptance (PRD §12)
8 spine tables at expected counts; Loaded/Unloaded variance ~0.6%; Mancor IN ≠ PA
(distinct); Grede = 4; one new `ops.mirror_load_log` row per run; verdict GREEN/YELLOW.
**YELLOW is a pass** (4 future-dated capture rows kept by design). RED blocks.

### Notes / gotchas
- `tblDeliveryTicket` primary key is **`DeliveryTicketID`** (not `ID`).
- Stage lives in `Finish`, not `ProcessStep`; normalized via `ref.stage_map`.
- `CustomerID` everywhere is a QuickBooks ListID GUID — resolve names via `mirror.customers`.
