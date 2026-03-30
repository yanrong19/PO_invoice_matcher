"""
PO Matching Tools
=================
All project-specific tools for both agents. Each follows the scaffold
contract: name, description, schema, run().

Tools never raise — they return error dicts the agent can read and recover from.
"""

import os
import json
import base64
import mimetypes
from pathlib import Path
from datetime import datetime, timezone

from agent_scaffold import BaseTool
from agent_scaffold.core.tools import ToolSchema
from agent_scaffold.core.state import AgentState
from agent_scaffold.core.errors import RetryableError

from supabase import create_client, Client
from schemas import PurchaseOrder, Invoice, MatchResult, LineDiscrepancy


# ═══════════════════════════════════════════════════════════════════
#  TOOL 1: ScanFolder
#  Used by: Preprocessing Agent (step: scan_folders)
#  Job: List all files in a given directory
# ═══════════════════════════════════════════════════════════════════

class ScanFolder(BaseTool):
    name = "scan_folder"
    description = "List all files in a directory, returning their paths and detected types."
    schema = ToolSchema(
        input_fields={
            "folder_path": "Absolute or relative path to the folder to scan",
        },
        output_fields={
            "files": "List of dicts with 'path', 'filename', and 'file_type' (pdf/jpg/csv/json)",
        },
    )

    SUPPORTED_TYPES = {
        ".pdf": "pdf",
        ".jpg": "jpg",
        ".jpeg": "jpg",
        ".png": "png",
        ".csv": "csv",
        ".json": "json",
    }

    def run(self, state: AgentState, **inputs) -> dict:
        folder = Path(inputs["folder_path"])

        if not folder.exists():
            return {"error": f"Folder not found: {folder}"}
        if not folder.is_dir():
            return {"error": f"Not a directory: {folder}"}

        files = []
        for f in sorted(folder.iterdir()):
            if f.is_file() and f.suffix.lower() in self.SUPPORTED_TYPES:
                files.append({
                    "path": str(f),
                    "filename": f.name,
                    "file_type": self.SUPPORTED_TYPES[f.suffix.lower()],
                })

        return {"files": files, "count": len(files)}


# ═══════════════════════════════════════════════════════════════════
#  TOOL 2: ReadFile
#  Used by: Preprocessing Agent (step: process_files)
#  Job: Read a file and return its content in a format ready for
#       either vision extraction or deterministic parsing
# ═══════════════════════════════════════════════════════════════════

class ReadFile(BaseTool):
    name = "read_file"
    description = "Read a file from disk. Returns base64 for images/PDFs, raw text for CSV/JSON."
    schema = ToolSchema(
        input_fields={
            "file_path": "Path to the file",
            "file_type": "One of: pdf, jpg, png, csv, json",
        },
        output_fields={
            "content": "File content (base64 string for binary, raw text for text files)",
            "encoding": "Either 'base64' or 'text'",
            "media_type": "MIME type of the file",
        },
    )

    def run(self, state: AgentState, **inputs) -> dict:
        file_path = Path(inputs["file_path"])
        file_type = inputs["file_type"]

        if not file_path.exists():
            return {"error": f"File not found: {file_path}"}

        try:
            if file_type in ("pdf", "jpg", "png"):
                with open(file_path, "rb") as f:
                    content = base64.b64encode(f.read()).decode("utf-8")
                media_types = {"pdf": "application/pdf", "jpg": "image/jpeg", "png": "image/png"}
                return {"content": content, "encoding": "base64", "media_type": media_types[file_type]}

            elif file_type in ("csv", "json"):
                with open(file_path, "r", encoding="utf-8-sig") as f:
                    content = f.read()
                media_type = "text/csv" if file_type == "csv" else "application/json"
                return {"content": content, "encoding": "text", "media_type": media_type}

            else:
                return {"error": f"Unsupported file type: {file_type}"}

        except Exception as e:
            return {"error": f"Failed to read {file_path}: {str(e)}"}


# ═══════════════════════════════════════════════════════════════════
#  TOOL 3: ExtractWithVision
#  Used by: Preprocessing Agent (step: process_files)
#  Job: Send an image/PDF to an LLM with vision and extract
#       structured PO or Invoice data
# ═══════════════════════════════════════════════════════════════════

class ExtractWithVision(BaseTool):
    name = "extract_with_vision"
    description = "Use an LLM with vision to extract structured PO or Invoice data from an image or PDF."
    schema = ToolSchema(
        input_fields={
            "base64_content": "Base64-encoded file content",
            "media_type": "MIME type (image/jpeg or application/pdf)",
            "document_type": "Either 'po' or 'invoice'",
            "source_file": "Original filename for reference",
        },
        output_fields={
            "extracted_data": "Dict matching PurchaseOrder or Invoice schema",
        },
    )

    def run(self, state: AgentState, **inputs) -> dict:
        import anthropic

        client = anthropic.Anthropic()
        doc_type = inputs["document_type"]

        if doc_type == "po":
            schema_desc = PurchaseOrder.model_json_schema()
            type_label = "Purchase Order"
        else:
            schema_desc = Invoice.model_json_schema()
            type_label = "Invoice"

        system_prompt = f"""You are a document extraction specialist. Extract structured data from this {type_label}.

Return ONLY valid JSON matching this schema — no markdown, no explanation:
{json.dumps(schema_desc, indent=2)}

Rules:
- Extract every line item you can see
- Calculate totals if not explicitly stated
- Use YYYY-MM-DD for dates
- For the currency field: only populate it if a currency is EXPLICITLY written on the document (e.g. a "Currency:" label, or currency codes like "USD", "EUR", "GBP"). Do NOT infer currency from symbols like $ or £ — set currency to null if it is not explicitly stated.
- If a field is unclear, make your best guess and note it in 'notes'
- For the source_file field, use: {inputs['source_file']}
"""

        # Build the content block based on media type
        if inputs["media_type"] == "application/pdf":
            doc_block = {
                "type": "document",
                "source": {
                    "type": "base64",
                    "media_type": "application/pdf",
                    "data": inputs["base64_content"],
                },
            }
        else:
            doc_block = {
                "type": "image",
                "source": {
                    "type": "base64",
                    "media_type": inputs["media_type"],
                    "data": inputs["base64_content"],
                },
            }

        try:
            response = client.messages.create(
                model="claude-sonnet-4-20250514",
                max_tokens=4096,
                system=system_prompt,
                messages=[{
                    "role": "user",
                    "content": [
                        doc_block,
                        {"type": "text", "text": f"Extract all data from this {type_label}. Return only JSON."},
                    ],
                }],
            )

            raw_text = response.content[0].text.strip()
            # Strip markdown fences if present
            if raw_text.startswith("```"):
                raw_text = raw_text.split("\n", 1)[1].rsplit("```", 1)[0].strip()

            extracted = json.loads(raw_text)
            return {"extracted_data": extracted}

        except json.JSONDecodeError as e:
            return {"error": f"LLM returned invalid JSON: {str(e)}", "raw_response": raw_text}
        except Exception as e:
            raise RetryableError(f"Vision extraction failed: {str(e)}")


# ═══════════════════════════════════════════════════════════════════
#  TOOL 4: ParseStructured
#  Used by: Preprocessing Agent (step: process_files)
#  Job: Deterministic parsing for CSV/JSON files — no LLM needed
# ═══════════════════════════════════════════════════════════════════

class ParseStructured(BaseTool):
    name = "parse_structured"
    description = "Parse CSV or JSON files into structured PO or Invoice data without using an LLM."
    schema = ToolSchema(
        input_fields={
            "content": "Raw text content of the file",
            "file_type": "Either 'csv' or 'json'",
            "document_type": "Either 'po' or 'invoice'",
            "source_file": "Original filename for reference",
        },
        output_fields={
            "extracted_data": "Dict matching PurchaseOrder or Invoice schema",
        },
    )

    def run(self, state: AgentState, **inputs) -> dict:
        file_type = inputs["file_type"]
        content = inputs["content"]
        doc_type = inputs["document_type"]
        source_file = inputs["source_file"]

        try:
            if file_type == "json":
                data = json.loads(content)
                # If it's already in the right shape, just add source_file
                data["source_file"] = source_file
                return {"extracted_data": data}

            elif file_type == "csv":
                import csv
                from io import StringIO

                # Split into metadata block (key-value pairs) and line items block
                # The two sections are separated by a blank line
                lines = content.splitlines()
                split_idx = next((i for i, l in enumerate(lines) if l.strip() == ""), None)

                if split_idx is not None:
                    meta_block = "\n".join(lines[:split_idx])
                    items_block = "\n".join(lines[split_idx + 1:])
                else:
                    meta_block = ""
                    items_block = content

                # Parse metadata key-value pairs
                meta = {}
                for row in csv.reader(StringIO(meta_block)):
                    if len(row) >= 2:
                        meta[row[0].strip()] = row[1].strip()

                # Parse line items table
                item_rows = list(csv.DictReader(StringIO(items_block)))

                if not item_rows and not meta:
                    return {"error": "CSV is empty"}

                line_items = []
                for i, row in enumerate(item_rows, 1):
                    desc = row.get("description") or row.get("item") or row.get("product") or ""
                    qty = float(row.get("quantity") or row.get("qty") or 0)
                    price = float(row.get("unit_price") or row.get("price") or 0)
                    total = float(row.get("total") or row.get("amount") or qty * price)

                    line_items.append({
                        "line_number": i,
                        "description": desc,
                        "quantity": qty,
                        "unit_price": price,
                        "total": total,
                    })

                # Extract the document ID — must be explicitly present in the metadata.
                # Do NOT fall back to filename: a missing ID is an error, not a guess.
                if doc_type == "po":
                    po_or_inv_number = (meta.get("po_number") or "").strip()
                    if not po_or_inv_number:
                        return {"error": f"PO number is missing from {source_file} — po_number field not found or empty"}
                else:
                    po_or_inv_number = (meta.get("invoice_number") or "").strip()
                    if not po_or_inv_number:
                        return {"error": f"Invoice number is missing from {source_file} — invoice_number field not found or empty"}
                vendor = meta.get("vendor_name") or meta.get("vendor") or "Unknown"
                date = meta.get("date") or ""
                currency = meta.get("currency") or None

                extracted = {
                    "line_items": line_items,
                    "vendor_name": vendor,
                    "date": date,
                    "currency": currency,
                    "total_amount": sum(li["total"] for li in line_items),
                    "source_file": source_file,
                }

                if doc_type == "po":
                    extracted["po_number"] = po_or_inv_number
                else:
                    extracted["invoice_number"] = po_or_inv_number
                    extracted["po_number"] = meta.get("po_number", "")

                return {"extracted_data": extracted}

            else:
                return {"error": f"Unsupported file type for parsing: {file_type}"}

        except Exception as e:
            return {"error": f"Parse failed: {str(e)}"}


# ═══════════════════════════════════════════════════════════════════
#  TOOL 5: WriteToSupabase
#  Used by: Preprocessing Agent (step: write_to_db)
#  Job: Write a normalized PO or Invoice record to Supabase
# ═══════════════════════════════════════════════════════════════════

class WriteToSupabase(BaseTool):
    name = "write_to_supabase"
    description = "Write a normalized PO or Invoice record to the appropriate Supabase table."
    schema = ToolSchema(
        input_fields={
            "table": "Table name: 'purchase_orders' or 'invoices'",
            "record": "Dict matching the table schema",
        },
        output_fields={
            "success": "Boolean",
            "id": "Inserted record ID",
        },
    )

    def _get_client(self) -> Client:
        url = os.environ.get("SUPABASE_URL")
        key = os.environ.get("SUPABASE_KEY")
        if not url or not key:
            raise RetryableError("SUPABASE_URL or SUPABASE_KEY not set in environment")
        return create_client(url, key)

    def run(self, state: AgentState, **inputs) -> dict:
        table = inputs["table"]
        record = inputs["record"]

        # Serialize line_items to JSON string if it's a list
        if "line_items" in record and isinstance(record["line_items"], list):
            record["line_items"] = json.dumps(record["line_items"])

        try:
            client = self._get_client()
            result = client.table(table).insert(record).execute()
            return {"success": True, "id": result.data[0]["id"] if result.data else None}
        except Exception as e:
            return {"error": f"Supabase write failed: {str(e)}", "success": False}


# ═══════════════════════════════════════════════════════════════════
#  TOOL 6: QuerySupabase
#  Used by: Discrepancy Agent (steps: fetch_unmatched, match_pairs)
#  Job: Read records from Supabase with optional filters
# ═══════════════════════════════════════════════════════════════════

class QuerySupabase(BaseTool):
    name = "query_supabase"
    description = "Query records from a Supabase table with optional filters."
    schema = ToolSchema(
        input_fields={
            "table": "Table name to query",
            "filters": "Optional dict of {column: value} equality filters",
            "limit": "Max records to return (default 100)",
        },
        output_fields={
            "records": "List of matching records",
            "count": "Number of records returned",
        },
    )

    def _get_client(self) -> Client:
        url = os.environ.get("SUPABASE_URL")
        key = os.environ.get("SUPABASE_KEY")
        if not url or not key:
            raise RetryableError("SUPABASE_URL or SUPABASE_KEY not set in environment")
        return create_client(url, key)

    def run(self, state: AgentState, **inputs) -> dict:
        table = inputs["table"]
        filters = inputs.get("filters", {})
        limit = inputs.get("limit", 100)

        try:
            client = self._get_client()
            query = client.table(table).select("*").limit(limit)

            for col, val in filters.items():
                query = query.eq(col, val)

            result = query.execute()

            # Parse line_items back from JSON string
            for record in result.data:
                if "line_items" in record and isinstance(record["line_items"], str):
                    record["line_items"] = json.loads(record["line_items"])

            return {"records": result.data, "count": len(result.data)}

        except Exception as e:
            return {"error": f"Supabase query failed: {str(e)}"}


# ═══════════════════════════════════════════════════════════════════
#  TOOL 7: CompareDocuments
#  Used by: Discrepancy Agent (step: compare_fields)
#  Job: Use LLM to compare a PO against an Invoice and return
#       structured discrepancies
# ═══════════════════════════════════════════════════════════════════

class CompareDocuments(BaseTool):
    name = "compare_documents"
    description = "Use an LLM to compare a PO against an Invoice and identify discrepancies."
    schema = ToolSchema(
        input_fields={
            "po_data": "Normalized PO dict",
            "invoice_data": "Normalized Invoice dict",
        },
        output_fields={
            "match_result": "Dict matching MatchResult schema",
        },
    )

    def run(self, state: AgentState, **inputs) -> dict:
        import anthropic

        po = inputs["po_data"]
        invoice = inputs["invoice_data"]
        client = anthropic.Anthropic()

        discrepancy_schema = {
            "type": "array",
            "items": LineDiscrepancy.model_json_schema(),
        }

        system_prompt = f"""You are a procurement auditor. Compare this Purchase Order against this Invoice.

Check ALL of the following:
1. Vendor name — must match between PO and Invoice. The comparison is case-insensitive and punctuation-insensitive (e.g. "Ltd" and "Ltd." are the same; "NORDIC SEAFOOD" and "Nordic Seafood" are the same). Any actual word difference is a mismatch — this includes different legal entity suffixes (e.g. "Ltd" vs "LLC", "Inc" vs "Corp", "AS" vs "GmbH") since these denote different legal entities.
2. Line item descriptions — match by description content, NOT by line number or position. The same items may appear in a different order.
3. Quantity — must match exactly for each line item.
4. Unit price — must match exactly for each line item.
5. Line total correctness — each line total must equal quantity × unit_price. Flag any line where this does not hold, even by a small rounding amount.
6. Items present on the PO but missing from the Invoice.
7. Items present on the Invoice but not on the PO (overbilling).
8. Grand total — Invoice total must equal the sum of all line totals.
9. Missing fields — flag any line item where description is blank/empty, quantity is 0 or missing, or unit_price is 0 or missing as a missing_field discrepancy. A value of 0 for price or quantity is not valid on a real invoice line. If you flag a field as missing_field, do NOT also flag it as price_mismatch or quantity_mismatch — missing_field takes precedence.

Do NOT flag currency differences — currency validation is handled separately upstream and will already be recorded.

Return ONLY a valid JSON array — no explanation, no markdown, no preamble. Start your response with `[`.
Each element must match this schema:
{json.dumps(discrepancy_schema, indent=2)}

Any difference — vendor, quantity, price, line total, rounding, missing item, extra item, grand total — must be reported as a discrepancy.
If there are NO discrepancies, return exactly: []
"""

        try:
            response = client.messages.create(
                model="claude-sonnet-4-20250514",
                max_tokens=4096,
                system=system_prompt,
                messages=[{
                    "role": "user",
                    "content": f"""PURCHASE ORDER:
{json.dumps(po, indent=2)}

INVOICE:
{json.dumps(invoice, indent=2)}

Compare these and return the discrepancies array.""",
                }],
            )

            raw_text = response.content[0].text.strip()
            if raw_text.startswith("```"):
                raw_text = raw_text.split("\n", 1)[1].rsplit("```", 1)[0].strip()
            # If the response isn't a bare JSON array, try to extract one from the text
            if not raw_text.startswith("["):
                import re
                m = re.search(r"\[.*\]", raw_text, re.DOTALL)
                raw_text = m.group(0) if m else "[]"

            discrepancies = json.loads(raw_text)

            # Determine overall status — full_match or mismatch only
            if not discrepancies:
                status = "full_match"
                summary = f"PO {po['po_number']} fully matches Invoice {invoice['invoice_number']}"
            else:
                status = "mismatch"
                summary = f"PO {po['po_number']} has {len(discrepancies)} discrepancy(ies)"

            match_result = {
                "po_number": po["po_number"],
                "invoice_number": invoice.get("invoice_number"),
                "status": status,
                "discrepancies": discrepancies,
                "summary": summary,
                "checked_at": datetime.now(timezone.utc).isoformat(),
            }

            return {"match_result": match_result}

        except json.JSONDecodeError as e:
            return {"error": f"LLM returned invalid JSON: {str(e)}"}
        except Exception as e:
            raise RetryableError(f"Comparison failed: {str(e)}")


# ═══════════════════════════════════════════════════════════════════
#  TOOL 8: WriteMatchResults
#  Used by: Discrepancy Agent (step: write_results)
#  Job: Write match results to the match_results table
# ═══════════════════════════════════════════════════════════════════

class WriteMatchResults(BaseTool):
    name = "write_match_results"
    description = "Write match results and audit trail to the match_results Supabase table."
    schema = ToolSchema(
        input_fields={
            "results": "List of MatchResult dicts to write",
        },
        output_fields={
            "success": "Boolean",
            "written_count": "Number of records written",
        },
    )

    def _get_client(self) -> Client:
        url = os.environ.get("SUPABASE_URL")
        key = os.environ.get("SUPABASE_KEY")
        if not url or not key:
            raise RetryableError("SUPABASE_URL or SUPABASE_KEY not set in environment")
        return create_client(url, key)

    def run(self, state: AgentState, **inputs) -> dict:
        results = inputs["results"]

        try:
            client = self._get_client()
            written = 0

            for result in results:
                # Serialize discrepancies to JSON string
                record = {**result}
                record["discrepancies"] = json.dumps(record.get("discrepancies", []))

                client.table("match_results").insert(record).execute()
                written += 1

            return {"success": True, "written_count": written}

        except Exception as e:
            return {"error": f"Failed to write results: {str(e)}", "success": False}
