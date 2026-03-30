"""
PO MATCHING PIPELINE
====================
Runs both agents in sequence:
  1. Preprocessing Agent → scans folders, extracts, validates, writes to DB
  2. Discrepancy Agent  → fetches from DB, matches, compares, writes results

Usage:
    python run_pipeline.py
    python run_pipeline.py --po-folder ./data/purchase_orders --invoice-folder ./data/invoices
"""

import argparse
import json
from datetime import datetime, timezone

from agent_scaffold import AgentRunner, load_config

from preprocessing_agent import PreprocessingAgent
from discrepancy_agent import DiscrepancyAgent


def run_pipeline(po_folder: str, invoice_folder: str):
    """Execute the full PO matching pipeline."""

    print("=" * 60)
    print("  PO MATCHING PIPELINE")
    print(f"  Started: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S UTC')}")
    print("=" * 60)

    # ── STAGE 1: Preprocessing ───────────────────────────────────

    print("\n" + "─" * 60)
    print("  STAGE 1: PREPROCESSING")
    print("─" * 60)

    preprocess_agent = PreprocessingAgent()
    preprocess_runner = AgentRunner(preprocess_agent)

    preprocess_state = preprocess_runner.run(
        task="Preprocess all PO and Invoice files",
        initial_data={
            "po_folder": po_folder,
            "invoice_folder": invoice_folder,
        },
    )

    if not preprocess_state.success:
        print(f"\n✗ Preprocessing failed: {preprocess_state.error}")
        print("Pipeline aborted.")
        return

    preprocess_result = preprocess_state.result
    print(f"\n  ✓ Preprocessing complete")
    print(f"    POs written:      {preprocess_result['pos_processed']}")
    print(f"    Invoices written: {preprocess_result['invoices_processed']}")
    folder_dups = preprocess_result.get("folder_duplicates", [])
    db_dups = preprocess_result.get("db_duplicates", [])
    if folder_dups:
        print(f"    Folder duplicates flagged: {len(folder_dups)}")
        for d in folder_dups:
            print(f"      - [{d['type']}] {d['id']} ({d['file']}): {d['reason']}")
    if db_dups:
        print(f"    DB duplicates flagged:     {len(db_dups)}")
        for d in db_dups:
            print(f"      - [{d['type']}] {d['id']} ({d['file']}): {d['reason']}")
    if preprocess_result["errors"]:
        print(f"    Errors:           {len(preprocess_result['errors'])}")
        for err in preprocess_result["errors"]:
            print(f"      - {err['file']}: {err['error']}")

    # Stop if nothing new was written — no point running Stage 2
    if preprocess_result["pos_processed"] == 0 and preprocess_result["invoices_processed"] == 0:
        total_dups = len(folder_dups) + len(db_dups)
        if total_dups > 0:
            print(f"\n  All files were duplicates ({total_dups} flagged). Nothing new to process.")
        else:
            print(f"\n  No records were written (check errors above).")
        print("  Pipeline stopped.")
        return

    # ── STAGE 2: Discrepancy Checking ────────────────────────────

    print("\n" + "─" * 60)
    print("  STAGE 2: DISCREPANCY CHECKING")
    print("─" * 60)

    discrepancy_agent = DiscrepancyAgent()
    discrepancy_runner = AgentRunner(discrepancy_agent)

    discrepancy_state = discrepancy_runner.run(
        task="Check all POs against invoices for discrepancies",
    )

    if not discrepancy_state.success:
        print(f"\n✗ Discrepancy checking failed: {discrepancy_state.error}")
        return

    result = discrepancy_state.result

    # ── FINAL REPORT ─────────────────────────────────────────────

    print("\n" + "=" * 60)
    print("  AUDIT REPORT")
    print("=" * 60)
    print(f"  POs checked:          {result['total_pos_checked']}")
    print(f"  Full matches:         {result['full_matches']}")
    print(f"  Mismatches:           {result['mismatches']}")
    print(f"  Unmatched POs:        {result['unmatched']}")
    print(f"  Orphan invoices:      {result.get('orphan_invoices', 0)}")
    print(f"  Total discrepancies:  {result['total_discrepancies']}")
    print("=" * 60)

    # Print detailed discrepancies
    if result["total_discrepancies"] > 0:
        print("\n  DISCREPANCY DETAILS:")
        print("  " + "─" * 56)
        for match in result["details"]:
            if match.get("discrepancies"):
                print(f"\n  PO {match['po_number']} → Invoice {match.get('invoice_number', 'N/A')}")
                print(f"  Status: {match['status'].upper()}")
                for d in match["discrepancies"]:
                    print(f"    🔴 [{d.get('discrepancy_type')}] {d.get('explanation')}")
                    print(f"       PO: {d.get('po_value')} → Invoice: {d.get('invoice_value')}")

    # Print unmatched POs
    unmatched = [m for m in result["details"] if m["status"] == "unmatched"]
    if unmatched:
        print("\n  UNMATCHED POs (no invoice found):")
        print("  " + "─" * 56)
        for m in unmatched:
            print(f"    - {m['po_number']}: {m['summary']}")

    # Print orphan invoices
    orphans = result.get("orphan_invoice_details", [])
    if orphans:
        print("\n  ORPHAN INVOICES (reference a PO that does not exist):")
        print("  " + "─" * 56)
        for o in orphans:
            po_ref = o['po_number_referenced']
            if po_ref:
                print(f"    - Invoice {o['invoice_number']} references non-existent PO {po_ref}")
            else:
                print(f"    - Invoice {o['invoice_number']} has no PO number specified")

    print(f"\n  Pipeline completed at {datetime.now(timezone.utc).strftime('%H:%M:%S UTC')}")


# ── CLI ──────────────────────────────────────────────────────────

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="PO Matching Pipeline")
    parser.add_argument(
        "--po-folder",
        default="./data/purchase_orders",
        help="Path to folder containing PO files (default: ./data/purchase_orders)",
    )
    parser.add_argument(
        "--invoice-folder",
        default="./data/invoices",
        help="Path to folder containing Invoice files (default: ./data/invoices)",
    )
    args = parser.parse_args()

    load_config()
    run_pipeline(args.po_folder, args.invoice_folder)
