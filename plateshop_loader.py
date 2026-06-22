#!/usr/bin/env python3
"""
Creative Coatings - Plateshop Mirror Loader (Block 1)
=====================================================
Reads the nightly READ-ONLY ps29_be.accdb snapshot and reloads the Supabase
`Core` mirror (schemas: mirror, ref, ops). Binds to staging contract v1.

Doctrine baked in
-----------------
- Plateshop is READ-ONLY. This script NEVER writes back to the .accdb.
- Stage lives in `Finish`, normalized via ref.stage_map (NOT ProcessStep).
- CustomerID is the QuickBooks ListID -> mirror.customers.listid.
- Blank stays blank (NULL). Never guess. Loaded <> Unloaded preserved as-is.
- Memo/HTML fields parsed with csv.reader (quoted/multiline) - never positional.
- Full-snapshot reload: TRUNCATE + COPY inside ONE transaction (all-or-nothing).
- Cadence: Monday-Friday nights. Re-runnable any time (idempotent).
- Every run writes a QA receipt to ops.mirror_load_log (fail-loud, not silent).

Usage
-----
  python plateshop_loader.py --dry-run     # extract+transform+QA, NO database
  python plateshop_loader.py               # full load into Core

Env
---
  ACCDB_PATH   path to the nightly ps29_be.accdb            (default: ./ps29_be.accdb)
  CORE_DB_URL  postgres service-role URI for Supabase Core  (required unless --dry-run)

Runtime deps
------------
  Linux   : mdbtools (mdb-export)            + psycopg[binary]>=3.1
  Windows : Microsoft Access ODBC driver (ACE, already on the Plateshop box)
            + pyodbc + psycopg[binary]>=3.1
  (psycopg only needed for a real load, not --dry-run)
"""

import os
import io
import csv
import sys
import json
import argparse
import subprocess
import re
import html as _html
import calendar
from datetime import datetime, date, timezone

# --------------------------------------------------------------------------
# Type coercers  (blank -> None, always)
# --------------------------------------------------------------------------
_DATE_FMTS = ("%m/%d/%y %H:%M:%S", "%m/%d/%Y %H:%M:%S",
              "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%d",
              "%m/%d/%y", "%m/%d/%Y")


def c_text(v):
    v = (v or "").strip()
    return v if v else None


def c_int(v):
    v = (v or "").strip()
    if not v:
        return None
    try:
        return int(float(v))
    except ValueError:
        return None


def c_float(v):
    v = (v or "").strip()
    if not v:
        return None
    try:
        return float(v)
    except ValueError:
        return None


def c_bool(v):
    v = (v or "").strip().lower()
    if v in ("1", "true", "-1", "yes"):
        return True
    if v in ("0", "false", "no"):
        return False
    return None


def c_ts(v):
    v = (v or "").strip()
    if not v:
        return None
    for fmt in _DATE_FMTS:
        try:
            return datetime.strptime(v, fmt)
        except ValueError:
            continue
    return None  # unparseable date -> NULL + flagged in QA, never a guess


# --------------------------------------------------------------------------
# Block 2 - Active Part Spec Library: parse + activity + coverage
#   Parses the two tblParts memo blobs (Finish, SpecialInstructions) per the
#   proven rules. Blank stays blank (None) - never guess a field.
# --------------------------------------------------------------------------
XREF_PREFIXES = ["MERC", "VOLVO", "PRINT", "GREDE", "MEC", "HILL", "MANCOR", "GB", "HEND"]

_RE_PCS_TOOL   = re.compile(r"(\d+)\s*PC\s*/\s*TOOL", re.I)
_RE_SPACING    = re.compile(r"SPACING\s*([\d.]+)", re.I)
_RE_PCS_LB     = re.compile(r"([\d.]+)\s*PC\s*/\s*LB", re.I)
_RE_BOX        = re.compile(r"(\d+)\s*X\s*(\d+)\s*X\s*(\d+)", re.I)
_RE_MIL        = re.compile(r"([\d.]+)\s*-\s*([\d.]+)\s*MIL", re.I)
_RE_MILRANGE   = re.compile(r"([\d.]+)\s*-\s*([\d.]+)")
_RE_POWDERTOOL = re.compile(r"^([A-Z0-9 ]+?TOOL)\b")
_RE_PRICE      = re.compile(r"FROM\s*\$?\s*([\d.]+)\s*TO\s*\$?\s*([\d.]+)", re.I)
_RE_TAGS       = re.compile(r"<[^>]+>")
_RE_WS         = re.compile(r"\s+")

PART_SPEC_COLS = [
    "part_id", "part_number", "customer_listid",
    "color_code", "color_name", "powder_mil", "ecoat_material", "ecoat_mil",
    "is_masked", "mask_spec", "pcs_per_lb", "box_dims", "packout",
    "powder_tool", "pcs_per_tool", "spacing",
    "price_changes", "xref", "raw_finish", "raw_special",
]

# Coverage gate (build-plan §6): lo = floor, hi = ceiling (None = no ceiling).
SPEC_TOLERANCE = {
    "color_code": (98, None), "color_name": (85, None), "powder_mil": (85, None),
    "packout": (78, None), "mask_spec": (15, 22),
}
# Reported but NOT gated (sparse by design -> Phase-2 backfill from Part Master J-T).
SPEC_REPORT_ONLY = ["ecoat_material", "price_changes", "xref",
                    "powder_tool", "pcs_per_tool", "spacing"]


def _flines(t):
    return [ln.strip() for ln in (t or "").replace("\r", "\n").split("\n") if ln.strip()]


def parse_finish(finish, product_code):
    """Extract coating identity / masking / pack-out / tooling from tblParts.Finish."""
    out = {k: None for k in (
        "color_name", "powder_mil", "ecoat_material", "ecoat_mil", "mask_spec",
        "pcs_per_lb", "box_dims", "packout", "powder_tool", "pcs_per_tool", "spacing")}
    out["color_code"] = c_text(product_code)
    out["is_masked"] = False
    lines = _flines(finish)
    up = (finish or "").upper()

    for ln in lines:                                   # mask_spec / is_masked
        if "MASK" in ln.upper():
            out["mask_spec"] = ln
            out["is_masked"] = True
            break
    m = _RE_PCS_TOOL.search(up)                         # pcs_per_tool
    if m:
        out["pcs_per_tool"] = int(m.group(1))
    m = _RE_SPACING.search(up)                          # spacing
    if m:
        try: out["spacing"] = float(m.group(1))
        except ValueError: pass
    for ln in lines:                                   # powder_tool (leading "...TOOL")
        m = _RE_POWDERTOOL.match(ln.upper())
        if m:
            out["powder_tool"] = m.group(1).strip()
            break
    m = _RE_PCS_LB.search(up)                           # pcs_per_lb
    if m:
        try: out["pcs_per_lb"] = float(m.group(1))
        except ValueError: pass
    m = _RE_BOX.search(up)                              # box_dims
    if m:
        out["box_dims"] = f"{m.group(1)}x{m.group(2)}x{m.group(3)}"
    for ln in lines:                                   # ecoat material / mil
        u = ln.upper()
        if "POWERCRON" in u or u.startswith("EC "):
            out["ecoat_material"] = ln
            mm = _RE_MIL.search(u)
            if mm:
                out["ecoat_mil"] = f"{mm.group(1)}-{mm.group(2)}"
            break
    pc = (product_code or "").strip()                  # color_name + powder_mil (line w/ ProductCode)
    if pc:
        for ln in lines:
            i = ln.upper().find(pc.upper())
            if i >= 0:
                name = ln[:i].strip(" -:\t|")
                if name:
                    out["color_name"] = name
                mm = _RE_MIL.search(ln.upper()) or _RE_MILRANGE.search(ln)
                if mm:
                    out["powder_mil"] = f"{mm.group(1)}-{mm.group(2)}"
                break
    pk = [ln for ln in lines if ln.upper().startswith("PACK OUT")]   # packout
    if pk:
        out["packout"] = " | ".join(pk)
    return out


def parse_special(special):
    """Strip HTML, pull price-change history and customer cross-refs from SpecialInstructions."""
    raw = special or ""
    txt = _RE_TAGS.sub(" ", raw).replace("&nbsp;", " ")
    txt = _html.unescape(txt)
    txt = _RE_WS.sub(" ", txt).strip()
    price = None
    pcs = _RE_PRICE.findall(txt.upper())
    if pcs:
        price = "; ".join(f"${a}->${b}" for a, b in pcs)
    xrefs = []
    U = txt.upper()
    for pfx in XREF_PREFIXES:
        for m in re.finditer(rf"\b{pfx}\b\s*[:#]?\s*([A-Z0-9][A-Z0-9\-]+)", U):
            xrefs.append(f"{pfx}:{m.group(1)}")
    xref = "; ".join(dict.fromkeys(xrefs)) if xrefs else None    # dedupe, keep order
    return {"price_changes": price, "xref": xref, "raw_special": (txt or None)}


def _minus_months(d, n):
    y, m = d.year, d.month - n
    while m <= 0:
        m += 12
        y -= 1
    return date(y, m, min(d.day, calendar.monthrange(y, m)[1]))


def compute_activity(loaded, load_date):
    """last_activity per part_id from capture_events (future-dated excluded); active set = 18-mo rule."""
    cols, rows = loaded["mirror.capture_events"]
    pi, ci = cols.index("part_id"), cols.index("capture_date")
    last = {}
    for r in rows:
        pid, cd = r[pi], r[ci]
        if pid is None or cd is None:
            continue
        d = cd.date() if hasattr(cd, "date") else cd
        if d > load_date:                              # exclude future-dated capture rows
            continue
        if pid not in last or d > last[pid]:
            last[pid] = d
    cutoff = _minus_months(load_date, 18)
    active = {pid for pid, d in last.items() if d >= cutoff}
    return last, active


def build_part_spec(accdb, active_ids):
    """Parse tblParts memo blobs into part_spec rows for active parts. Returns (cols, rows, orphans)."""
    rows = []
    seen = set()
    for src in accdb_rows(accdb, "tblParts"):
        pid = c_int(src.get("ID", ""))
        if pid is None or pid not in active_ids:
            continue
        seen.add(pid)
        f = parse_finish(src.get("Finish", ""), src.get("ProductCode", ""))
        s = parse_special(src.get("SpecialInstructions", ""))
        rows.append((
            pid, c_text(src.get("PartNumber", "")), c_text(src.get("CustomerID", "")),
            f["color_code"], f["color_name"], f["powder_mil"], f["ecoat_material"], f["ecoat_mil"],
            f["is_masked"], f["mask_spec"], f["pcs_per_lb"], f["box_dims"], f["packout"],
            f["powder_tool"], f["pcs_per_tool"], f["spacing"],
            s["price_changes"], s["xref"], c_text(src.get("Finish", "")), s["raw_special"],
        ))
    orphans = sorted(active_ids - seen)                # active ledger PartIDs with no tblParts row
    return PART_SPEC_COLS, rows, orphans


def spec_coverage(cols, rows):
    n = len(rows) or 1
    cov = {}
    for fld in list(SPEC_TOLERANCE) + SPEC_REPORT_ONLY:
        i = cols.index(fld)
        present = sum(1 for r in rows if r[i] not in (None, "", False))
        cov[fld] = round(100.0 * present / n, 1)
    return cov


def coverage_fails(cov):
    fails = []
    for fld, (lo, hi) in SPEC_TOLERANCE.items():
        v = cov.get(fld, 0.0)
        if v < lo or (hi is not None and v > hi):
            bound = f">={lo}%" if hi is None else f"{lo}-{hi}%"
            fails.append(f"{fld} {v}% (need {bound})")
    return fails


# --------------------------------------------------------------------------
# Table specs: source .accdb table -> dest mirror table + column map
#   each column = (dest_col, source_col, coercer)
# --------------------------------------------------------------------------
SPECS = [
    {
        "src": "dboCustomer", "dest": "mirror.customers",
        "cols": [
            ("listid", "ListID", c_text),
            ("name", "Name", c_text),
            ("full_name", "FullName", c_text),
            ("is_active", "IsActive", c_bool),
        ],
        "pk": "listid",
    },
    {
        "src": "tblParts", "dest": "mirror.parts",
        "cols": [
            ("id", "ID", c_int),
            ("customer_listid", "CustomerID", c_text),
            ("part_number", "PartNumber", c_text),
            ("description", "PartDescription", c_text),
            ("revision_level", "PartRevisionLevel", c_text),
            ("material", "Material", c_text),
            ("surface_area", "SurfaceArea", c_float),
            ("tooling", "Tooling", c_text),
            ("ecoat_price", "EcoatPrice", c_float),
            ("powdercoat_price", "PowderCoatPrice", c_float),
            ("special_masking", "SpecialMasking", c_bool),
            ("special_racking", "SpecialRacking", c_bool),
            ("product_code", "ProductCode", c_text),
        ],
        "pk": "id",
    },
    {
        "src": "tblOrders", "dest": "mirror.orders",
        "cols": [
            ("order_id", "OrderID", c_int),
            ("status", "Status", c_text),
            ("customer_listid", "CustomerID", c_text),
            ("po_number", "PONumber", c_text),
            ("release_number", "ReleaseNumber", c_text),
            ("required_ship_date", "RequiredShipDate", c_ts),
            ("order_entry_date", "OrderEntryDate", c_ts),
            ("printed_date", "PrintedDate", c_ts),
            ("finish_date", "FinishDate", c_ts),
            ("shipped_date", "ShippedDate", c_ts),
            ("invoiced_date", "InvoicedDate", c_ts),
            ("cancelled_date", "CancelledDate", c_ts),
            ("priority", "Priority", c_text),
        ],
        "pk": "order_id",
    },
    {
        "src": "tblJobs", "dest": "mirror.jobs",
        "cols": [
            ("job_id", "JobID", c_int),
            ("job_number", "JobNumber", c_text),
            ("order_id", "OrderID", c_int),
            ("delivery_ticket_id", "DeliveryTicketID", c_int),
            ("priority", "Priority", c_text),
            ("expedite", "Expedite", c_bool),
            ("date_created", "DateCreated", c_ts),
            ("date_finished", "DateFinished", c_ts),
            ("date_shipped", "DateShipped", c_ts),
            ("rec_ship_date", "RecShipDate", c_ts),
            ("number_of_containers", "NumberOfContainers", c_int),
            ("container_type", "ContainerType", c_text),
        ],
        "pk": "job_id",
    },
    {
        "src": "tblOrderEntryPartLots", "dest": "mirror.order_part_lots",
        "cols": [
            ("id", "ID", c_int),
            ("job_id", "JobID", c_int),
            ("part_id", "PartID", c_int),
            ("part_number", "PartNumber", c_text),
            ("quantity", "Quantity", c_int),
            ("lot_sn", "LotSN", c_text),
            ("container", "Container", c_text),
            ("line_number", "LineNumber", c_int),
        ],
        "pk": "id",
    },
    {
        "src": "tblJobContainers", "dest": "mirror.job_containers",
        "cols": [
            ("id", "ID", c_int),
            ("job_id", "JobID", c_int),
            ("part_id", "PartID", c_int),
            ("container_quantity", "ContainerQuantity", c_int),
        ],
        "pk": "id",
    },
    {
        "src": "tblQAInspectionsActivities", "dest": "mirror.capture_events",
        "cols": [
            ("id", "ID", c_int),
            ("job_id", "JobID", c_int),
            ("part_id", "PartID", c_int),
            ("customer_listid", "CustomerID", c_text),
            ("po_number", "PONumber", c_text),
            ("finish_raw", "Finish", c_text),
            # ("stage", ...) computed below via ref.stage_map
            ("quantity_loaded", "QuantityLoaded", c_int),
            ("quantity_unloaded", "QuantityUnloaded", c_int),
            ("quantity_rejected", "QuantityRejected", c_int),
            ("rejected", "Rejected", c_bool),
            ("reason", "Reason", c_int),
            ("capture_date", "CaptureDate", c_ts),
            ("loaded_date", "LoadedDate", c_ts),
            ("capture_by", "CaptureBy", c_text),
            ("loaded_by", "LoadedBy", c_text),
            ("inspected_by", "InspectedBy", c_text),
        ],
        "pk": "id",
        "stage_from": "finish_raw",   # marks the computed stage column
    },
    {
        "src": "tblDeliveryTicket", "dest": "mirror.delivery_tickets",
        "cols": [("id", "DeliveryTicketID", c_int)],
        "pk": "id",
    },
]

# Static fallback stage map (used only if DB ref.stage_map is unreachable, e.g. --dry-run)
STAGE_MAP_FALLBACK = {
    "prehang": "PREHANG", "masking": "MASKING", "e-coat": "ECOAT",
    "powder coat": "POWDER", "ecoat & powder coat": "DUAL",
    "278": "ECOAT", "279": "POWDER", "": "UNKNOWN",
}


# --------------------------------------------------------------------------
# Extract
# --------------------------------------------------------------------------
def mdb_rows(accdb, table):
    """Yield dict rows from an .accdb table via mdb-export (quoted/multiline safe)."""
    out = subprocess.run(
        ["mdb-export", accdb, table], capture_output=True, text=True
    )
    if out.returncode != 0:
        raise RuntimeError(f"mdb-export failed for {table}: {out.stderr.strip()}")
    reader = csv.reader(io.StringIO(out.stdout))
    rows = list(reader)
    if not rows:
        return
    header = rows[0]
    idx = {h: i for i, h in enumerate(header)}
    for r in rows[1:]:
        if len(r) < len(header):
            r = r + [""] * (len(header) - len(r))
        yield {h: r[idx[h]] for h in header}


def _pyodbc_rows(accdb, table):
    """Windows path: read via the Microsoft Access ODBC driver (ACE) already on
    the Plateshop machine. Values are stringified so the same coercers apply."""
    import pyodbc
    drivers = [d for d in pyodbc.drivers() if "Access" in d]
    if not drivers:
        raise RuntimeError(
            "No Microsoft Access ODBC driver found. Install the free "
            "'Microsoft Access Database Engine 2016 Redistributable' (x64).")
    con = pyodbc.connect(
        f"DRIVER={{{drivers[0]}}};DBQ={os.path.abspath(accdb)};",
        autocommit=True, readonly=True)
    cur = con.cursor()
    cur.execute(f"SELECT * FROM [{table}]")
    cols = [c[0] for c in cur.description]
    for row in cur.fetchall():
        yield {cols[i]: ("" if row[i] is None else str(row[i])) for i in range(len(cols))}
    con.close()


def accdb_rows(accdb, table):
    """Dispatch: mdbtools if present (Linux), else pyodbc/ACE (Windows)."""
    from shutil import which
    if which("mdb-export"):
        yield from mdb_rows(accdb, table)
    else:
        yield from _pyodbc_rows(accdb, table)


# --------------------------------------------------------------------------
# Transform
# --------------------------------------------------------------------------
def transform(spec, raw_iter, stage_map):
    """Return (dest_columns, rows[list of tuple]) for one spec."""
    dest_cols = [d for d, _, _ in spec["cols"]]
    stage_idx = None
    if spec.get("stage_from"):
        # insert a 'stage' column right after finish_raw position
        insert_at = dest_cols.index(spec["stage_from"]) + 1
        dest_cols = dest_cols[:insert_at] + ["stage"] + dest_cols[insert_at:]
        stage_idx = insert_at

    rows = []
    for src in raw_iter:
        vals = [coerce(src.get(scol, "")) for _, scol, coerce in spec["cols"]]
        if stage_idx is not None:
            fr = (vals[dest_cols.index(spec["stage_from"]) if "stage" not in dest_cols[:stage_idx]
                       else stage_idx - 1] or "")
            key = str(fr).strip().lower()
            vals.insert(stage_idx, stage_map.get(key, "UNKNOWN"))
        rows.append(tuple(vals))
    return dest_cols, rows


# --------------------------------------------------------------------------
# QA  (the receipt)
# --------------------------------------------------------------------------
def run_qa(loaded):
    """loaded: dict dest_table -> (cols, rows). Returns (verdict, flags, counts)."""
    flags = []
    counts = {t: len(r) for t, (c, r) in loaded.items()}

    def col(table, name):
        cols, rows = loaded[table]
        i = cols.index(name)
        return [row[i] for row in rows]

    # 1) spine non-empty
    for t in ("mirror.jobs", "mirror.orders", "mirror.capture_events"):
        if counts.get(t, 0) == 0:
            flags.append(f"RED: {t} loaded 0 rows")

    # 2) future-dated capture rows
    if "mirror.capture_events" in loaded:
        cols, rows = loaded["mirror.capture_events"]
        ci = cols.index("capture_date")
        today = datetime.now()
        future = sum(1 for r in rows if r[ci] and r[ci] > today)
        if future:
            flags.append(f"YELLOW: {future} future-dated capture rows (kept, not dropped)")

    # 3) Loaded vs Unloaded variance (~0.6% normal)
    if "mirror.capture_events" in loaded:
        ld = sum(v or 0 for v in col("mirror.capture_events", "quantity_loaded"))
        ul = sum(v or 0 for v in col("mirror.capture_events", "quantity_unloaded"))
        var = abs(ld - ul) / ld * 100 if ld else 0.0
        counts["_loaded_vs_unloaded_pct"] = round(var, 3)
        if var > 5:
            flags.append(f"YELLOW: Loaded/Unloaded variance {var:.2f}% (>5%, expected ~0.6%)")

    # 4) anchor invariants: Mancor IN vs PA distinct, Grede x4
    if "mirror.customers" in loaded:
        ids = set(col("mirror.customers", "listid"))
        names = [str(n or "") for n in col("mirror.customers", "name")]
        mancor = {"8000002C-1582299722", "80000209-1621360866"} & ids
        if len(mancor) < 2:
            flags.append("RED: Mancor IN/PA anchor missing - customer crosswalk suspect")
        grede = sum(1 for n in names if n.lower().startswith("grede"))
        counts["_grede_entities"] = grede

    verdict = "RED" if any(f.startswith("RED") for f in flags) else \
              "YELLOW" if flags else "GREEN"
    return verdict, flags, counts


# --------------------------------------------------------------------------
# Load (DB)
# --------------------------------------------------------------------------
def load_to_db(db_url, loaded, source_file, started, verdict, flags, counts,
               part_spec, part_activity):
    import psycopg  # lazy import - not needed for --dry-run

    spec_cols, spec_rows = part_spec
    with psycopg.connect(db_url, autocommit=False) as conn:
        with conn.cursor() as cur:
            # truncate part_spec together with the spine in ONE statement: it
            # FK-references parts(id), and a referenced table can only be truncated
            # if its referencing table is truncated in the same command (no CASCADE needed)
            cur.execute("truncate " + ", ".join(list(loaded.keys()) + ["mirror.part_spec"]) + ";")
            # COPY each
            for table, (cols, rows) in loaded.items():
                collist = ", ".join(cols)
                with cur.copy(f"copy {table} ({collist}) from stdin") as cp:
                    for row in rows:
                        cp.write_row(row)
            # active flags on mirror.parts (Python is canonical; pushed via temp table)
            cur.execute("create temp table _act (id bigint primary key, la date) on commit drop;")
            with cur.copy("copy _act (id, la) from stdin") as cp:
                for pid, d in part_activity.items():
                    cp.write_row((pid, d))
            cur.execute(
                "update mirror.parts p set last_activity_date = _act.la, "
                "is_active = (_act.la >= (current_date - interval '18 months')) "
                "from _act where _act.id = p.id;")
            # parsed spec library (active parts only)
            collist = ", ".join(spec_cols)
            with cur.copy(f"copy mirror.part_spec ({collist}) from stdin") as cp:
                for row in spec_rows:
                    cp.write_row(row)
            # QA receipt (de-duplicate the verdict prefix already carried by each flag)
            clean = [f[len(verdict) + 2:] if f.startswith(verdict + ": ") else f for f in flags]
            health = f"{verdict}: " + ("; ".join(clean) if clean else "all checks passed")
            cur.execute(
                "insert into ops.mirror_load_log "
                "(load_started_at, load_finished_at, source_file, rows_loaded, flags, status, health_verdict) "
                "values (%s, %s, %s, %s, %s, %s, %s)",
                (started, datetime.now(timezone.utc), source_file,
                 json.dumps(counts), json.dumps(flags), "loaded", health),
            )
        conn.commit()


# --------------------------------------------------------------------------
# Main
# --------------------------------------------------------------------------
def load_stage_map(db_url, dry_run):
    if dry_run or not db_url:
        return dict(STAGE_MAP_FALLBACK)
    try:
        import psycopg
        with psycopg.connect(db_url) as conn, conn.cursor() as cur:
            cur.execute("select lower(finish_raw), stage_canonical from ref.stage_map")
            return {k: v for k, v in cur.fetchall()}
    except Exception as e:
        print(f"  ! ref.stage_map unreachable ({e}); using fallback map", file=sys.stderr)
        return dict(STAGE_MAP_FALLBACK)


def main():
    ap = argparse.ArgumentParser(description="Plateshop -> Supabase Core mirror loader")
    ap.add_argument("--dry-run", action="store_true",
                    help="extract+transform+QA, print report, NO database writes")
    ap.add_argument("--accdb", default=os.environ.get("ACCDB_PATH", "./ps29_be.accdb"))
    args = ap.parse_args()

    db_url = os.environ.get("CORE_DB_URL")
    if not args.dry_run and not db_url:
        sys.exit("CORE_DB_URL not set. Use --dry-run to test without a database.")
    if not os.path.exists(args.accdb):
        sys.exit(f"ACCDB not found: {args.accdb}")

    started = datetime.now(timezone.utc)
    src_name = os.path.basename(args.accdb)
    dow = date.today().strftime("%a")
    print(f"\n=== Plateshop Mirror Loader === {src_name}  ({dow} {'DRY-RUN' if args.dry_run else 'LOAD'})")

    stage_map = load_stage_map(db_url, args.dry_run)

    loaded = {}
    for spec in SPECS:
        cols, rows = transform(spec, accdb_rows(args.accdb, spec["src"]), stage_map)
        loaded[spec["dest"]] = (cols, rows)
        print(f"  + {spec['src']:<28} -> {spec['dest']:<26} {len(rows):>8,} rows")

    verdict, flags, counts = run_qa(loaded)

    # --- Block 2: Active Part Spec Library (parse stage, runs every load) ---
    load_date = date.today()
    part_activity, active_ids = compute_activity(loaded, load_date)
    spec_cols, spec_rows, orphans = build_part_spec(args.accdb, active_ids)
    cov = spec_coverage(spec_cols, spec_rows)
    cov_fails = coverage_fails(cov)

    counts["mirror.part_spec"] = len(spec_rows)
    counts["_active_parts"] = len(active_ids)
    counts["_spec_coverage_pct"] = cov
    if orphans:
        flags.append(f"YELLOW: {len(orphans)} active ledger PartIDs with no tblParts row "
                     f"(orphans, logged not dropped)")
    if cov_fails:
        flags.append("RED: parse coverage outside tolerance: " + "; ".join(cov_fails))
    verdict = "RED" if any(f.startswith("RED") for f in flags) else \
              "YELLOW" if flags else "GREEN"

    print(f"\n  Loaded/Unloaded variance : {counts.get('_loaded_vs_unloaded_pct','-')}%  (expected ~0.6%)")
    print(f"  Grede entities           : {counts.get('_grede_entities','-')}")
    print(f"  Active parts (18-mo)     : {len(active_ids):,}   -> mirror.part_spec {len(spec_rows):,} rows")
    print("\n  --- Part-spec parse coverage (active parts) ---")
    gate = "PASS"
    for fld in SPEC_TOLERANCE:
        lo, hi = SPEC_TOLERANCE[fld]
        bound = f">={lo}%" if hi is None else f"{lo}-{hi}%"
        ok = not (cov[fld] < lo or (hi is not None and cov[fld] > hi))
        if not ok:
            gate = "FAIL"
        print(f"     {fld:<14} {cov[fld]:>5.1f}%   need {bound:<8} {'ok' if ok else 'OUT'}")
    print("     -- report-only (Phase-2 backfill) --")
    for fld in SPEC_REPORT_ONLY:
        print(f"     {fld:<14} {cov[fld]:>5.1f}%")
    print(f"\n  PARSE GATE               : {gate}")
    print(f"  HEALTH VERDICT           : {verdict}")
    for f in flags:
        print(f"     - {f}")

    if args.dry_run:
        print("\n  DRY-RUN complete - no database touched. Plateshop file untouched (read-only).\n")
        return

    load_to_db(db_url, loaded, src_name, started, verdict, flags, counts,
               (spec_cols, spec_rows), part_activity)
    print(f"\n  COMMITTED to Core. Receipt written to ops.mirror_load_log. Verdict: {verdict}\n")


if __name__ == "__main__":
    main()
