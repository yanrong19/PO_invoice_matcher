"""
PO Invoice Matcher — Streamlit Frontend
========================================
Provides a UI to manage input files, run the matching pipeline
with live progress output, and review the final audit results.
"""

import os
import sys
import json
import subprocess
from pathlib import Path

import streamlit as st
from dotenv import load_dotenv

load_dotenv()

# ── Constants ──────────────────────────────────────────────────────────────────

PROJECT_ROOT = Path(__file__).parent
PO_FOLDER    = PROJECT_ROOT / "data" / "purchase_orders"
INV_FOLDER   = PROJECT_ROOT / "data" / "invoices"
SUPPORTED    = {".pdf", ".png", ".jpg", ".jpeg", ".csv", ".json"}

TYPE_COLOURS = {
    "PDF":  "#ef4444",
    "PNG":  "#8b5cf6",
    "JPG":  "#8b5cf6",
    "JPEG": "#8b5cf6",
    "CSV":  "#10b981",
    "JSON": "#3b82f6",
}

# ── Page config ────────────────────────────────────────────────────────────────

st.set_page_config(
    page_title="PO Invoice Matcher",
    page_icon="🧾",
    layout="wide",
)

# ── Global CSS ─────────────────────────────────────────────────────────────────

st.markdown("""
<style>
    /* Tighter top padding */
    .block-container { padding-top: 2rem; }

    /* File type pill */
    .type-pill {
        display: inline-block;
        padding: 1px 8px;
        border-radius: 999px;
        font-size: 0.68rem;
        font-weight: 700;
        letter-spacing: 0.04em;
        color: white;
        vertical-align: middle;
        margin-left: 6px;
    }

    /* File row */
    .file-item {
        padding: 5px 2px;
        border-bottom: 1px solid rgba(128,128,128,0.15);
        font-size: 0.9rem;
    }

    /* Status badges */
    .badge {
        display: inline-block;
        padding: 2px 10px;
        border-radius: 999px;
        font-size: 0.72rem;
        font-weight: 700;
        letter-spacing: 0.03em;
        text-transform: uppercase;
        vertical-align: middle;
    }
    .badge-match     { background:#d1fae5; color:#065f46; }
    .badge-mismatch  { background:#fee2e2; color:#991b1b; }
    .badge-unmatched { background:#fef3c7; color:#92400e; }
    .badge-orphan    { background:#ede9fe; color:#5b21b6; }

    /* Discrepancy card */
    .disc-card {
        background: rgba(239,68,68,0.06);
        border-left: 3px solid #ef4444;
        padding: 8px 14px;
        margin: 5px 0 5px 16px;
        border-radius: 0 6px 6px 0;
        font-size: 0.875rem;
        line-height: 1.5;
    }
    .disc-type {
        font-weight: 700;
        text-transform: uppercase;
        font-size: 0.72rem;
        letter-spacing: 0.04em;
        color: #dc2626;
    }
    .disc-values {
        font-size: 0.8rem;
        opacity: 0.7;
        margin-top: 2px;
    }

    /* Result row */
    .result-row {
        padding: 10px 6px;
        border-bottom: 1px solid rgba(128,128,128,0.12);
    }
    .po-label {
        font-weight: 600;
        font-size: 0.95rem;
    }
    .inv-label {
        font-size: 0.85rem;
        opacity: 0.65;
        margin-left: 4px;
    }

    /* Section headers */
    h3 { margin-top: 0.2rem !important; }

    /* Metric tweak */
    [data-testid="stMetricValue"] { font-size: 1.9rem !important; }
    [data-testid="stMetricLabel"] { font-size: 0.85rem !important; }
</style>
""", unsafe_allow_html=True)


# ── Helpers ────────────────────────────────────────────────────────────────────

def get_files(folder: Path) -> list[dict]:
    """Return a sorted list of supported files in a folder."""
    if not folder.exists():
        return []
    out = []
    for f in sorted(folder.iterdir()):
        if f.is_file() and f.suffix.lower() in SUPPORTED:
            size = f.stat().st_size
            size_str = (
                f"{size} B" if size < 1024
                else f"{size/1024:.1f} KB" if size < 1024**2
                else f"{size/1024**2:.1f} MB"
            )
            ext = f.suffix.upper().lstrip(".")
            out.append({"name": f.name, "type": ext, "size": size_str})
    return out


def save_file(uploaded, folder: Path):
    folder.mkdir(parents=True, exist_ok=True)
    dest = folder / uploaded.name
    dest.write_bytes(uploaded.getbuffer())


def get_supabase():
    url = os.environ.get("SUPABASE_URL")
    key = os.environ.get("SUPABASE_KEY")
    if not url or not key:
        return None
    from supabase import create_client
    return create_client(url, key)


def load_match_results() -> list[dict]:
    client = get_supabase()
    if not client:
        return []
    try:
        resp = client.table("match_results").select("*").order("checked_at", desc=False).execute()
        rows = resp.data or []
        for r in rows:
            raw = r.get("discrepancies")
            if isinstance(raw, str):
                try:
                    r["discrepancies"] = json.loads(raw)
                except Exception:
                    r["discrepancies"] = []
            elif raw is None:
                r["discrepancies"] = []
        return rows
    except Exception as e:
        st.error(f"Could not load results from Supabase: {e}")
        return []


def clear_all_tables():
    client = get_supabase()
    if not client:
        st.error("Supabase not configured.")
        return False
    try:
        client.table("match_results").delete().neq("po_number",      "__CLEAR__").execute()
        client.table("purchase_orders").delete().neq("po_number",    "__CLEAR__").execute()
        client.table("invoices").delete().neq("invoice_number",      "__CLEAR__").execute()
        return True
    except Exception as e:
        st.error(f"Failed to clear tables: {e}")
        return False


def parse_orphans(output_lines: list[str]) -> list[str]:
    """Extract orphan invoice lines from the final report section of pipeline stdout.
    Only matches the report-section lines (start with '- Invoice'), not the
    stage-2 progress lines (start with '⚠ Orphan:'), avoiding duplicates."""
    orphans = []
    for line in output_lines:
        stripped = line.strip()
        if stripped.startswith("- Invoice"):
            orphans.append(stripped.lstrip("- "))
    return orphans


def render_file_list(files: list[dict]):
    if not files:
        st.caption("No files in this folder yet.")
        return
    for f in files:
        colour = TYPE_COLOURS.get(f["type"], "#6b7280")
        st.markdown(
            f'<div class="file-item">'
            f'📄 {f["name"]}'
            f'<span class="type-pill" style="background:{colour}">{f["type"]}</span>'
            f'<span style="float:right;font-size:0.78rem;opacity:0.5">{f["size"]}</span>'
            f'</div>',
            unsafe_allow_html=True,
        )


# ── Session state ──────────────────────────────────────────────────────────────

for key, default in [
    ("pipeline_ran", False),
    ("pipeline_success", None),
    ("pipeline_output", []),
]:
    if key not in st.session_state:
        st.session_state[key] = default


# ══════════════════════════════════════════════════════════════════════════════
#  HEADER
# ══════════════════════════════════════════════════════════════════════════════

st.title("🧾 PO Invoice Matcher")
st.caption(
    "Upload purchase orders and invoices, run the matching pipeline, "
    "and review the discrepancy audit report."
)
st.divider()


# ══════════════════════════════════════════════════════════════════════════════
#  SECTION 1 — DOCUMENT FOLDERS
# ══════════════════════════════════════════════════════════════════════════════

st.subheader("Document Folders")

po_col, gap, inv_col = st.columns([5, 0.4, 5])

with po_col:
    po_files = get_files(PO_FOLDER)
    st.markdown(f"**📁 Purchase Orders** &nbsp; <span style='opacity:0.5;font-size:0.85rem'>{len(po_files)} file(s)</span>", unsafe_allow_html=True)
    render_file_list(po_files)
    st.markdown("")
    uploaded_pos = st.file_uploader(
        "Drop PO files here",
        type=["pdf", "png", "jpg", "jpeg", "csv", "json"],
        accept_multiple_files=True,
        key="po_uploader",
    )
    if uploaded_pos:
        for f in uploaded_pos:
            save_file(f, PO_FOLDER)
        st.success(f"Saved {len(uploaded_pos)} file(s) to Purchase Orders folder.")
        st.rerun()

with inv_col:
    inv_files = get_files(INV_FOLDER)
    st.markdown(f"**📁 Invoices** &nbsp; <span style='opacity:0.5;font-size:0.85rem'>{len(inv_files)} file(s)</span>", unsafe_allow_html=True)
    render_file_list(inv_files)
    st.markdown("")
    uploaded_invs = st.file_uploader(
        "Drop invoice files here",
        type=["pdf", "png", "jpg", "jpeg", "csv", "json"],
        accept_multiple_files=True,
        key="inv_uploader",
    )
    if uploaded_invs:
        for f in uploaded_invs:
            save_file(f, INV_FOLDER)
        st.success(f"Saved {len(uploaded_invs)} file(s) to Invoices folder.")
        st.rerun()

st.divider()


# ══════════════════════════════════════════════════════════════════════════════
#  SECTION 2 — PIPELINE CONTROLS
# ══════════════════════════════════════════════════════════════════════════════

st.subheader("Pipeline")

btn_col1, btn_col2, _ = st.columns([1.4, 1.4, 6])

with btn_col1:
    run_clicked = st.button("▶  Run Pipeline", type="primary", use_container_width=True)

with btn_col2:
    clear_clicked = st.button("🗑  Clear Database", use_container_width=True)

if clear_clicked:
    if clear_all_tables():
        st.session_state.pipeline_ran = False
        st.session_state.pipeline_output = []
        st.session_state.pipeline_success = None
        st.success("All tables cleared. Ready for a fresh run.")
        st.rerun()

# ── Run pipeline ───────────────────────────────────────────────────────────────

if run_clicked:
    if not po_files and not inv_files:
        st.warning("Both folders are empty — upload files before running.")
    else:
        st.session_state.pipeline_ran    = False
        st.session_state.pipeline_output = []
        st.session_state.pipeline_success = None

        with st.status("Running pipeline…", expanded=True) as status:
            output_placeholder = st.empty()
            lines = []

            env = os.environ.copy()
            env["PYTHONIOENCODING"] = "utf-8"
            env["PYTHONUNBUFFERED"] = "1"

            process = subprocess.Popen(
                [sys.executable, "-u", "run_pipeline.py"],
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                bufsize=1,
                cwd=str(PROJECT_ROOT),
                env=env,
            )

            for line in iter(process.stdout.readline, ""):
                lines.append(line.rstrip())
                output_placeholder.code("\n".join(lines), language=None)

            process.wait()
            st.session_state.pipeline_output  = lines
            st.session_state.pipeline_ran     = True
            st.session_state.pipeline_success = (process.returncode == 0)

            if process.returncode == 0:
                status.update(
                    label="Pipeline completed successfully.",
                    state="complete",
                    expanded=False,
                )
            else:
                status.update(
                    label="Pipeline encountered an error — see output above.",
                    state="error",
                    expanded=True,
                )

# ── Previous output (collapsed after re-runs) ─────────────────────────────────

elif st.session_state.pipeline_ran and st.session_state.pipeline_output:
    with st.expander("Pipeline output from last run", expanded=False):
        st.code("\n".join(st.session_state.pipeline_output), language=None)


# ══════════════════════════════════════════════════════════════════════════════
#  SECTION 3 — AUDIT RESULTS
# ══════════════════════════════════════════════════════════════════════════════

if st.session_state.pipeline_ran:
    st.divider()
    st.subheader("Audit Results")

    if not st.session_state.pipeline_success:
        st.error("Pipeline did not complete successfully. Fix the errors above and re-run.")
    else:
        results = load_match_results()

        if not results:
            st.info("No results found in the database.")
        else:
            full_matches = [r for r in results if r["status"] == "full_match"]
            mismatches   = [r for r in results if r["status"] == "mismatch"]
            unmatched    = [r for r in results if r["status"] == "unmatched"]
            total_disc   = sum(len(r.get("discrepancies") or []) for r in results)
            orphans      = parse_orphans(st.session_state.pipeline_output)

            # ── Summary metrics ────────────────────────────────────────────

            c1, c2, c3, c4, c5, c6 = st.columns(6)
            c1.metric("POs Checked",         len(results))
            c2.metric("Full Matches",         len(full_matches))
            c3.metric("Mismatches",           len(mismatches))
            c4.metric("Unmatched POs",        len(unmatched))
            c5.metric("Orphan Invoices",      len(orphans))
            c6.metric("Total Discrepancies",  total_disc)

            st.markdown("")

            # ── Full matches ───────────────────────────────────────────────

            if full_matches:
                with st.expander(f"✅  Full Matches  ({len(full_matches)})", expanded=False):
                    for r in full_matches:
                        inv = r.get("invoice_number") or "—"
                        st.markdown(
                            f'<div class="result-row">'
                            f'<span class="badge badge-match">Full Match</span>'
                            f'<span class="po-label">  PO {r["po_number"]}</span>'
                            f'<span class="inv-label">→ Invoice {inv}</span>'
                            f'</div>',
                            unsafe_allow_html=True,
                        )

            # ── Mismatches ─────────────────────────────────────────────────

            if mismatches:
                with st.expander(f"🔴  Mismatches  ({len(mismatches)})", expanded=True):
                    for r in mismatches:
                        inv  = r.get("invoice_number") or "—"
                        disc = r.get("discrepancies") or []
                        st.markdown(
                            f'<div class="result-row">'
                            f'<span class="badge badge-mismatch">Mismatch</span>'
                            f'<span class="po-label">  PO {r["po_number"]}</span>'
                            f'<span class="inv-label">→ Invoice {inv}</span>'
                            f'<span style="font-size:0.8rem;opacity:0.6;margin-left:10px">'
                            f'{len(disc)} discrepancy(ies)</span>'
                            f'</div>',
                            unsafe_allow_html=True,
                        )
                        for d in disc:
                            dtype   = d.get("discrepancy_type", "").replace("_", " ").upper()
                            explain = d.get("explanation", "")
                            po_val  = d.get("po_value", "")
                            inv_val = d.get("invoice_value", "")
                            st.markdown(
                                f'<div class="disc-card">'
                                f'<span class="disc-type">{dtype}</span><br>'
                                f'{explain}'
                                f'<div class="disc-values">PO: {po_val} &nbsp;→&nbsp; Invoice: {inv_val}</div>'
                                f'</div>',
                                unsafe_allow_html=True,
                            )
                        st.markdown("")

            # ── Unmatched POs ──────────────────────────────────────────────

            if unmatched:
                with st.expander(f"⚠️  Unmatched POs  ({len(unmatched)})", expanded=True):
                    for r in unmatched:
                        st.markdown(
                            f'<div class="result-row">'
                            f'<span class="badge badge-unmatched">Unmatched</span>'
                            f'<span class="po-label">  PO {r["po_number"]}</span>'
                            f'<span class="inv-label"> — {r.get("summary", "No invoice found")}</span>'
                            f'</div>',
                            unsafe_allow_html=True,
                        )

            # ── Orphan invoices ────────────────────────────────────────────

            if orphans:
                with st.expander(f"👻  Orphan Invoices  ({len(orphans)})", expanded=True):
                    st.caption("These invoices reference a PO number that does not exist in the system.")
                    for line in orphans:
                        st.markdown(
                            f'<div class="result-row">'
                            f'<span class="badge badge-orphan">Orphan</span>'
                            f'<span style="margin-left:8px;font-size:0.9rem">{line}</span>'
                            f'</div>',
                            unsafe_allow_html=True,
                        )
