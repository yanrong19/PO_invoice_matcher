"""
PREPROCESSING AGENT
===================
Scans PO and Invoice folders, extracts structured data from each file
(vision for PDFs/images, deterministic parsing for CSV/JSON), validates
against the Pydantic schema, and writes normalized records to Supabase.

Run standalone:
    python preprocessing_agent.py

Or via pipeline:
    python run_pipeline.py
"""

from pathlib import Path

from agent_scaffold import BaseAgent, AgentRunner, load_config
from agent_scaffold.core.state import AgentState

from tools import (
    ScanFolder,
    ReadFile,
    ExtractWithVision,
    ParseStructured,
    WriteToSupabase,
    QuerySupabase,
)
from schemas import PurchaseOrder, Invoice


class PreprocessingAgent(BaseAgent):
    name = "preprocessing_agent"

    # ── Register tools ───────────────────────────────────────────

    def define_tools(self, registry):
        registry.register(ScanFolder())
        registry.register(ReadFile())
        registry.register(ExtractWithVision())
        registry.register(ParseStructured())
        registry.register(WriteToSupabase())
        registry.register(QuerySupabase())

    # ── Define pipeline steps ────────────────────────────────────

    def define_steps(self):
        return [
            ("scan_folders", "Scan PO and Invoice folders for files"),
            ("process_files", "Extract structured data from each file"),
            ("deduplicate_folders", "Flag and remove duplicate IDs within the folders"),
            ("check_existing_records", "Flag and remove records already in the database"),
            ("validate_records", "Validate extracted data against schemas"),
            ("write_to_db", "Write valid records to Supabase"),
        ]

    # ── Step implementations ─────────────────────────────────────

    def step_scan_folders(self, state: AgentState):
        """Scan both input folders and store file lists in state."""
        po_folder = state.get("po_folder")
        invoice_folder = state.get("invoice_folder")

        po_result = self.use_tool("scan_folder", folder_path=po_folder)
        if "error" in po_result:
            state.set("error", f"PO folder scan failed: {po_result['error']}")
            return

        inv_result = self.use_tool("scan_folder", folder_path=invoice_folder)
        if "error" in inv_result:
            state.set("error", f"Invoice folder scan failed: {inv_result['error']}")
            return

        state.set("po_files", po_result["files"])
        state.set("invoice_files", inv_result["files"])

        print(f"  Found {po_result['count']} PO files, {inv_result['count']} Invoice files")

    def step_process_files(self, state: AgentState):
        """Extract structured data from every file using the appropriate method."""
        po_files = state.get("po_files", [])
        invoice_files = state.get("invoice_files", [])

        extracted_pos = []
        extracted_invoices = []
        errors = []

        # Process POs
        for file_info in po_files:
            result = self._extract_single_file(file_info, document_type="po")
            if "error" in result:
                errors.append({"file": file_info["filename"], "error": result["error"]})
                print(f"  ✗ {file_info['filename']}: {result['error']}")
            else:
                extracted_pos.append(result["extracted_data"])
                print(f"  ✓ {file_info['filename']} → PO extracted")

        # Process Invoices
        for file_info in invoice_files:
            result = self._extract_single_file(file_info, document_type="invoice")
            if "error" in result:
                errors.append({"file": file_info["filename"], "error": result["error"]})
                print(f"  ✗ {file_info['filename']}: {result['error']}")
            else:
                extracted_invoices.append(result["extracted_data"])
                print(f"  ✓ {file_info['filename']} → Invoice extracted")

        state.set("extracted_pos", extracted_pos)
        state.set("extracted_invoices", extracted_invoices)
        state.set("extraction_errors", errors)

    def step_deduplicate_folders(self, state: AgentState):
        """Flag and remove duplicate PO/invoice numbers within the current batch."""
        extracted_pos = state.get("extracted_pos", [])
        extracted_invoices = state.get("extracted_invoices", [])
        folder_duplicates = []

        seen_po_numbers = {}
        unique_pos = []
        for po in extracted_pos:
            po_number = po.get("po_number", "")
            if po_number in seen_po_numbers:
                folder_duplicates.append({
                    "type": "PO", "id": po_number,
                    "file": po.get("source_file"),
                    "reason": f"Duplicate of {seen_po_numbers[po_number]} in folder",
                })
                print(f"  ⚠ Duplicate PO in folder, skipped: {po_number} ({po.get('source_file')})")
            else:
                seen_po_numbers[po_number] = po.get("source_file")
                unique_pos.append(po)

        seen_inv_numbers = {}
        unique_invoices = []
        for inv in extracted_invoices:
            inv_number = inv.get("invoice_number", "")
            if inv_number in seen_inv_numbers:
                folder_duplicates.append({
                    "type": "Invoice", "id": inv_number,
                    "file": inv.get("source_file"),
                    "reason": f"Duplicate of {seen_inv_numbers[inv_number]} in folder",
                })
                print(f"  ⚠ Duplicate Invoice in folder, skipped: {inv_number} ({inv.get('source_file')})")
            else:
                seen_inv_numbers[inv_number] = inv.get("source_file")
                unique_invoices.append(inv)

        state.set("extracted_pos", unique_pos)
        state.set("extracted_invoices", unique_invoices)
        state.set("folder_duplicates", folder_duplicates)

        if folder_duplicates:
            print(f"  {len(folder_duplicates)} folder duplicate(s) flagged and skipped")
        else:
            print(f"  No folder duplicates found")

    def step_check_existing_records(self, state: AgentState):
        """Flag and remove records whose PO/invoice number already exists in the database."""
        extracted_pos = state.get("extracted_pos", [])
        extracted_invoices = state.get("extracted_invoices", [])
        db_duplicates = []

        # Fetch existing IDs from database
        existing_pos = self.use_tool("query_supabase", table="purchase_orders")
        existing_po_numbers = {r.get("po_number") for r in existing_pos.get("records", [])}

        existing_invs = self.use_tool("query_supabase", table="invoices")
        existing_inv_numbers = {r.get("invoice_number") for r in existing_invs.get("records", [])}

        unique_pos = []
        for po in extracted_pos:
            po_number = po.get("po_number", "")
            if po_number in existing_po_numbers:
                db_duplicates.append({
                    "type": "PO", "id": po_number,
                    "file": po.get("source_file"),
                    "reason": "Already exists in database",
                })
                print(f"  ⚠ PO already in database, skipped: {po_number}")
            else:
                unique_pos.append(po)

        unique_invoices = []
        for inv in extracted_invoices:
            inv_number = inv.get("invoice_number", "")
            if inv_number in existing_inv_numbers:
                db_duplicates.append({
                    "type": "Invoice", "id": inv_number,
                    "file": inv.get("source_file"),
                    "reason": "Already exists in database",
                })
                print(f"  ⚠ Invoice already in database, skipped: {inv_number}")
            else:
                unique_invoices.append(inv)

        state.set("extracted_pos", unique_pos)
        state.set("extracted_invoices", unique_invoices)
        state.set("db_duplicates", db_duplicates)

        if db_duplicates:
            print(f"  {len(db_duplicates)} database duplicate(s) flagged and skipped")
        else:
            print(f"  No database duplicates found")

    def step_validate_records(self, state: AgentState):
        """Validate each extracted record against the Pydantic schema."""
        valid_pos = []
        valid_invoices = []
        validation_errors = state.get("extraction_errors", [])

        for po_data in state.get("extracted_pos", []):
            try:
                validated = PurchaseOrder(**po_data)
                if not validated.po_number.strip():
                    raise ValueError("po_number is missing or empty — cannot process a PO without an identifier")
                valid_pos.append(validated.model_dump())
                print(f"  ✓ PO {validated.po_number} validated")
            except Exception as e:
                validation_errors.append({
                    "file": po_data.get("source_file", "unknown"),
                    "error": f"Validation failed: {str(e)}",
                })
                print(f"  ✗ PO validation failed: {str(e)}")

        for inv_data in state.get("extracted_invoices", []):
            try:
                validated = Invoice(**inv_data)
                if not validated.invoice_number.strip():
                    raise ValueError("invoice_number is missing or empty — cannot process an invoice without an identifier")
                valid_invoices.append(validated.model_dump())
                print(f"  ✓ Invoice {validated.invoice_number} validated")
            except Exception as e:
                validation_errors.append({
                    "file": inv_data.get("source_file", "unknown"),
                    "error": f"Validation failed: {str(e)}",
                })
                print(f"  ✗ Invoice validation failed: {str(e)}")

        state.set("valid_pos", valid_pos)
        state.set("valid_invoices", valid_invoices)
        state.set("all_errors", validation_errors)

        print(f"\n  Summary: {len(valid_pos)} valid POs, {len(valid_invoices)} valid Invoices, {len(validation_errors)} errors")

    def step_write_to_db(self, state: AgentState):
        """Write all validated records to Supabase."""
        written_pos = 0
        written_invoices = 0

        for po in state.get("valid_pos", []):
            result = self.use_tool("write_to_supabase", table="purchase_orders", record=po)
            if result.get("success"):
                written_pos += 1
            else:
                print(f"  ✗ Failed to write PO {po.get('po_number')}: {result.get('error')}")

        for inv in state.get("valid_invoices", []):
            result = self.use_tool("write_to_supabase", table="invoices", record=inv)
            if result.get("success"):
                written_invoices += 1
            else:
                print(f"  ✗ Failed to write Invoice {inv.get('invoice_number')}: {result.get('error')}")

        state.set("written_pos", written_pos)
        state.set("written_invoices", written_invoices)

        print(f"  Wrote {written_pos} POs and {written_invoices} Invoices to Supabase")

    # ── Final output ─────────────────────────────────────────────

    def synthesize_result(self, state: AgentState):
        return {
            "pos_processed": state.get("written_pos", 0),
            "invoices_processed": state.get("written_invoices", 0),
            "errors": state.get("all_errors", []),
            "folder_duplicates": state.get("folder_duplicates", []),
            "db_duplicates": state.get("db_duplicates", []),
            "status": "complete",
        }

    # ── Helpers ──────────────────────────────────────────────────

    def _extract_single_file(self, file_info: dict, document_type: str) -> dict:
        """Route a single file to the right extraction method."""
        file_type = file_info["file_type"]

        # Step 1: Read the file
        read_result = self.use_tool(
            "read_file",
            file_path=file_info["path"],
            file_type=file_type,
        )
        if "error" in read_result:
            return read_result

        # Step 2: Extract based on file type
        if file_type in ("pdf", "jpg", "png"):
            # Vision extraction — needs LLM
            return self.use_tool(
                "extract_with_vision",
                base64_content=read_result["content"],
                media_type=read_result["media_type"],
                document_type=document_type,
                source_file=file_info["filename"],
            )
        else:
            # Deterministic parsing — no LLM
            return self.use_tool(
                "parse_structured",
                content=read_result["content"],
                file_type=file_type,
                document_type=document_type,
                source_file=file_info["filename"],
            )


# ── Standalone execution ─────────────────────────────────────────

if __name__ == "__main__":
    load_config()

    agent = PreprocessingAgent()
    runner = AgentRunner(agent)

    state = runner.run(
        task="Preprocess all PO and Invoice files",
        initial_data={
            "po_folder": "./data/purchase_orders",
            "invoice_folder": "./data/invoices",
        },
    )

    print(f"\nSuccess: {state.success}")
    print(f"Result: {state.result}")
    runner.print_summary()
