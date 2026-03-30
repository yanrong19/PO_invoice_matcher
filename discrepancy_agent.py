"""
DISCREPANCY CHECKER AGENT
==========================
Fetches normalized POs and Invoices from Supabase, matches them by PO
number, uses an LLM to compare line items field-by-field, categorizes
discrepancies, and writes the results + audit trail back to Supabase.

Run standalone:
    python discrepancy_agent.py

Or via pipeline:
    python run_pipeline.py
"""

from datetime import datetime, timezone

from agent_scaffold import BaseAgent, AgentRunner, load_config
from agent_scaffold.core.state import AgentState

from tools import QuerySupabase, CompareDocuments, WriteMatchResults
from schemas import MatchStatus


class DiscrepancyAgent(BaseAgent):
    name = "discrepancy_agent"

    # ── Register tools ───────────────────────────────────────────

    def define_tools(self, registry):
        registry.register(QuerySupabase())
        registry.register(CompareDocuments())
        registry.register(WriteMatchResults())

    # ── Define pipeline steps ────────────────────────────────────

    def define_steps(self):
        return [
            ("fetch_data", "Fetch all POs and Invoices from Supabase"),
            ("match_pairs", "Match POs to Invoices by PO number, detect orphan invoices"),
            ("compare_fields", "Pre-validate and compare each matched pair"),
            ("write_results", "Write match results and audit trail to Supabase"),
        ]

    # ── Step implementations ─────────────────────────────────────

    def step_fetch_data(self, state: AgentState):
        """Pull all POs and Invoices from Supabase."""
        po_result = self.use_tool("query_supabase", table="purchase_orders")
        if "error" in po_result:
            state.set("error", f"Failed to fetch POs: {po_result['error']}")
            return

        inv_result = self.use_tool("query_supabase", table="invoices")
        if "error" in inv_result:
            state.set("error", f"Failed to fetch Invoices: {inv_result['error']}")
            return

        state.set("all_pos", po_result["records"])
        state.set("all_invoices", inv_result["records"])

        print(f"  Fetched {po_result['count']} POs and {inv_result['count']} Invoices")

    def step_match_pairs(self, state: AgentState):
        """Group all invoices for each PO together. Flag orphan invoices."""
        all_pos = state.get("all_pos", [])
        all_invoices = state.get("all_invoices", [])

        # Group invoices by PO number
        invoice_groups = {}
        for inv in all_invoices:
            po_num = inv.get("po_number", "")
            if po_num not in invoice_groups:
                invoice_groups[po_num] = []
            invoice_groups[po_num].append(inv)

        all_po_numbers = {po.get("po_number") for po in all_pos}
        matched_groups = []
        unmatched_pos = []
        orphan_invoices = []

        # Invoices referencing a PO that does not exist in the system (or has no PO number)
        for po_num, invs in invoice_groups.items():
            if po_num not in all_po_numbers:
                for inv in invs:
                    orphan_invoices.append(inv)
                    if po_num:
                        print(f"  ⚠ Orphan: Invoice {inv.get('invoice_number')} references non-existent PO {po_num}")
                    else:
                        print(f"  ⚠ Orphan: Invoice {inv.get('invoice_number')} has no PO number specified")

        for po in all_pos:
            po_number = po.get("po_number", "")
            matching_invoices = invoice_groups.get(po_number, [])

            if matching_invoices:
                inv_numbers = ", ".join(inv.get("invoice_number", "") for inv in matching_invoices)
                matched_groups.append({"po": po, "invoices": matching_invoices})
                print(f"  ✓ PO {po_number} → {inv_numbers}")
            else:
                unmatched_pos.append(po)
                print(f"  ✗ PO {po_number} → No matching invoice found")

        state.set("matched_groups", matched_groups)
        state.set("unmatched_pos", unmatched_pos)
        state.set("orphan_invoices", orphan_invoices)

        print(f"\n  {len(matched_groups)} matched POs, {len(unmatched_pos)} unmatched POs, {len(orphan_invoices)} orphan invoice(s)")

    def step_compare_fields(self, state: AgentState):
        """Pre-validate each invoice then run LLM comparison per PO."""
        matched_groups = state.get("matched_groups", [])
        unmatched_pos = state.get("unmatched_pos", [])
        results = []

        for group in matched_groups:
            po = group["po"]
            invoices = group["invoices"]

            pre_discrepancies = []
            valid_invoices = []

            # Currency is a PO-level attribute — check once against the first invoice
            # so we don't report the same issue N times for split invoices
            currency_checked = False

            for inv in invoices:
                # Missing date: invoice must have a parseable date
                missing_date_error = self._missing_date_check(inv)
                if missing_date_error:
                    pre_discrepancies.append(missing_date_error)
                    print(f"    ⚠ Invoice {inv.get('invoice_number')} excluded — missing date")
                    continue  # Exclude this invoice from comparison

                # Date continuity: an invoice cannot predate its PO
                date_error = self._date_continuity_check(po, inv)
                if date_error:
                    pre_discrepancies.append(date_error)
                    print(f"    ⚠ Invoice {inv.get('invoice_number')} excluded — predates PO")
                    continue  # Exclude this invoice from comparison

                # Currency: PO and invoice must use the same currency (report once per PO)
                if not currency_checked:
                    currency_error = self._currency_check(po, inv)
                    if currency_error:
                        pre_discrepancies.append(currency_error)
                    currency_checked = True

                valid_invoices.append(inv)

            if not valid_invoices:
                # All invoices were excluded by pre-validation
                all_inv_numbers = ", ".join(inv.get("invoice_number", "") for inv in invoices)
                results.append({
                    "po_number": po["po_number"],
                    "invoice_number": all_inv_numbers,
                    "status": "mismatch",
                    "discrepancies": pre_discrepancies,
                    "summary": f"PO {po['po_number']} — all invoices excluded by pre-validation",
                    "checked_at": datetime.now(timezone.utc).isoformat(),
                })
                print(f"  ⚠ PO {po['po_number']} — all invoices excluded, skipping LLM comparison")
                continue

            combined = self._merge_invoices(valid_invoices)
            print(f"  Comparing PO {po['po_number']} vs {combined['invoice_number']}...")

            comparison = self.use_tool(
                "compare_documents",
                po_data=po,
                invoice_data=combined,
            )

            if "error" in comparison:
                print(f"    ✗ Comparison failed: {comparison['error']}")
                results.append({
                    "po_number": po["po_number"],
                    "invoice_number": combined["invoice_number"],
                    "status": "mismatch",
                    "discrepancies": pre_discrepancies,
                    "summary": f"Comparison failed: {comparison['error']}",
                    "checked_at": datetime.now(timezone.utc).isoformat(),
                })
            else:
                match_result = comparison["match_result"]
                # Merge pre-validation discrepancies with LLM-found discrepancies
                all_discrepancies = pre_discrepancies + match_result.get("discrepancies", [])
                if all_discrepancies:
                    match_result["status"] = "mismatch"
                    match_result["discrepancies"] = all_discrepancies
                    match_result["summary"] = f"PO {po['po_number']} has {len(all_discrepancies)} discrepancy(ies)"
                status_icon = "✓" if match_result["status"] == "full_match" else "⚠"
                print(f"    {status_icon} {match_result['summary']}")
                results.append(match_result)

        # Unmatched POs
        for po in unmatched_pos:
            results.append({
                "po_number": po["po_number"],
                "invoice_number": None,
                "status": "unmatched",
                "discrepancies": [],
                "summary": f"PO {po['po_number']} has no corresponding invoice",
                "checked_at": datetime.now(timezone.utc).isoformat(),
            })

        state.set("match_results", results)

    def step_write_results(self, state: AgentState):
        """Write all match results to Supabase."""
        results = state.get("match_results", [])

        if not results:
            print("  No results to write")
            return

        write_result = self.use_tool("write_match_results", results=results)

        if write_result.get("success"):
            print(f"  Wrote {write_result['written_count']} results to match_results table")
        else:
            print(f"  ✗ Write failed: {write_result.get('error')}")
            state.set("write_error", write_result.get("error"))

    # ── Final output ─────────────────────────────────────────────

    def synthesize_result(self, state: AgentState):
        results = state.get("match_results", [])
        orphan_invoices = state.get("orphan_invoices", [])

        full_matches = sum(1 for r in results if r["status"] == "full_match")
        mismatches = sum(1 for r in results if r["status"] == "mismatch")
        unmatched = sum(1 for r in results if r["status"] == "unmatched")
        total_discrepancies = sum(len(r.get("discrepancies", [])) for r in results)

        return {
            "total_pos_checked": len(results),
            "full_matches": full_matches,
            "mismatches": mismatches,
            "unmatched": unmatched,
            "orphan_invoices": len(orphan_invoices),
            "orphan_invoice_details": [
                {
                    "invoice_number": inv.get("invoice_number"),
                    "po_number_referenced": inv.get("po_number"),
                }
                for inv in orphan_invoices
            ],
            "total_discrepancies": total_discrepancies,
            "details": results,
            "audit_generated_at": datetime.now(timezone.utc).isoformat(),
        }

    # ── Pre-validation helpers ────────────────────────────────────

    def _parse_date(self, date_str):
        """Parse a date string trying multiple common formats. Returns datetime or None."""
        if not date_str:
            return None
        for fmt in ["%Y-%m-%d", "%m/%d/%Y", "%d/%m/%Y", "%d-%m-%Y"]:
            try:
                return datetime.strptime(date_str.strip(), fmt)
            except ValueError:
                continue
        return None

    def _missing_date_check(self, invoice):
        """
        An invoice must have a valid, parseable date. An undated invoice
        cannot be processed — payment terms and date continuity cannot be verified.
        Returns a discrepancy dict if date is absent or unparseable, None otherwise.
        """
        date_str = invoice.get("date", "")
        if not date_str or not self._parse_date(date_str):
            return {
                "discrepancy_type": "missing_field",
                "field": "date",
                "po_value": "required",
                "invoice_value": date_str or "not specified",
                "explanation": (
                    f"Invoice {invoice.get('invoice_number')} has no valid date — "
                    f"an invoice date is required to verify payment terms and temporal validity"
                ),
            }
        return None

    def _date_continuity_check(self, po, invoice):
        """
        An invoice must be dated on or after the PO it references.
        Logically, a supplier cannot issue an invoice for goods before a purchase
        order has been raised. Flag and exclude any invoice that predates its PO.
        Returns a discrepancy dict if check fails, None otherwise.
        """
        po_date = self._parse_date(po.get("date", ""))
        inv_date = self._parse_date(invoice.get("date", ""))
        if po_date and inv_date and inv_date < po_date:
            return {
                "discrepancy_type": "date_continuity_error",
                "field": "date",
                "po_value": po.get("date", ""),
                "invoice_value": invoice.get("date", ""),
                "explanation": (
                    f"Invoice {invoice.get('invoice_number')} is dated {invoice.get('date')} "
                    f"which is before the PO date {po.get('date')} — an invoice cannot "
                    f"logically predate the purchase order it references"
                ),
            }
        return None

    def _currency_check(self, po, invoice):
        """
        PO and invoice must both specify a currency and it must be the same.
        A missing currency on either document is flagged — payment cannot be
        processed when the currency is unknown or differs.
        Returns a discrepancy dict if check fails, None otherwise.
        """
        po_currency = (po.get("currency") or "").strip().upper() or None
        inv_currency = (invoice.get("currency") or "").strip().upper() or None

        if po_currency is None or inv_currency is None:
            missing_on = "PO" if po_currency is None else f"Invoice {invoice.get('invoice_number')}"
            return {
                "discrepancy_type": "currency_mismatch",
                "field": "currency",
                "po_value": po_currency or "not specified",
                "invoice_value": inv_currency or "not specified",
                "explanation": (
                    f"Currency is not specified on the {missing_on} — "
                    f"payment currency cannot be confirmed"
                ),
            }

        if po_currency != inv_currency:
            return {
                "discrepancy_type": "currency_mismatch",
                "field": "currency",
                "po_value": po_currency,
                "invoice_value": inv_currency,
                "explanation": (
                    f"Invoice {invoice.get('invoice_number')} is billed in {inv_currency} "
                    f"but the purchase order specifies {po_currency} — payment cannot be "
                    f"processed when currencies differ"
                ),
            }
        return None

    # ── Invoice merge helper ──────────────────────────────────────

    def _merge_invoices(self, invoices: list) -> dict:
        """Merge multiple invoices for the same PO into a single combined invoice."""
        if len(invoices) == 1:
            return invoices[0]

        import json

        all_line_items = []
        line_num = 1
        for inv in invoices:
            items = inv.get("line_items", [])
            if isinstance(items, str):
                items = json.loads(items)
            for item in items:
                all_line_items.append({**item, "line_number": line_num})
                line_num += 1

        invoice_numbers = ", ".join(inv.get("invoice_number", "") for inv in invoices)
        total = sum(inv.get("total_amount", 0) for inv in invoices)

        return {
            **invoices[0],
            "invoice_number": invoice_numbers,
            "line_items": all_line_items,
            "total_amount": total,
        }


# ── Standalone execution ─────────────────────────────────────────

if __name__ == "__main__":
    load_config()

    agent = DiscrepancyAgent()
    runner = AgentRunner(agent)

    state = runner.run(task="Check all POs against invoices for discrepancies")

    print(f"\nSuccess: {state.success}")
    if state.result:
        r = state.result
        print(f"\n{'='*50}")
        print(f"AUDIT SUMMARY")
        print(f"{'='*50}")
        print(f"POs checked:       {r['total_pos_checked']}")
        print(f"Full matches:      {r['full_matches']}")
        print(f"Mismatches:        {r['mismatches']}")
        print(f"Unmatched POs:     {r['unmatched']}")
        print(f"Orphan invoices:   {r['orphan_invoices']}")
        print(f"Total issues:      {r['total_discrepancies']}")

    runner.print_summary()
