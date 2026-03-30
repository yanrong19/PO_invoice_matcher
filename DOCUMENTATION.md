# PO Matching Pipeline — Documentation

## Overview

This project is a two-stage AI pipeline that automates the matching of Purchase Orders (POs) against supplier Invoices. It extracts structured data from documents in multiple formats, stores them in a database, and then compares each PO against its corresponding invoice(s) to identify discrepancies.

The pipeline is designed to catch real-world issues that occur in procurement: wrong prices, short deliveries, overbilling, vendor fraud indicators, temporal impossibilities, currency confusion, duplicate submissions, and missing or malformed data.

---

## How to Run

### Prerequisites

- Python 3.12
- A Supabase project with three tables: `purchase_orders`, `invoices`, `match_results`
- An Anthropic API key

### Setup

```
py -3.12 -m venv venv
venv\Scripts\activate          # Windows CMD
pip install -r requirements.txt
```

Create a `.env` file in the project root:

```
ANTHROPIC_API_KEY=your_key_here
SUPABASE_URL=your_project_url
SUPABASE_KEY=your_service_role_key
```

### Generating test data

```
del data\purchase_orders\*.* /q
del data\invoices\*.* /q
python generate_test_data.py
```

This populates `data/purchase_orders/` and `data/invoices/` with all PO and invoice files covering every test scenario.

### Running the pipeline (CLI)

```
python run_pipeline.py
```

Optional flags:

```
python run_pipeline.py --po-folder ./data/purchase_orders --invoice-folder ./data/invoices
```

### Running the frontend (Streamlit)

```
streamlit run app.py
```

Opens at `http://localhost:8501`. The UI allows uploading files, running the pipeline with live output, clearing the database, and reviewing results.

---

## Architecture

The project is built on a shared agent scaffold (`agent_scaffold/`) that provides the base classes every agent uses. The two domain agents live at the project root and are fully independent — they communicate only through the Supabase database.

```
run_pipeline.py  (or app.py for the UI)
    │
    ├── Stage 1: PreprocessingAgent
    │       Scans folders → extracts data → deduplicates → validates → writes to DB
    │
    └── Stage 2: DiscrepancyAgent
            Reads from DB → matches POs to invoices → pre-validates → compares → writes results
```

---

## Stage 1: Preprocessing Agent

**File:** `preprocessing_agent.py`

Scans the input folders, extracts structured data from each document, removes duplicates, validates against the schema, and writes clean records to Supabase.

### Steps

| Step | What it does |
|------|-------------|
| `scan_folders` | Lists all supported files (PDF, PNG, JPG, CSV, JSON) in both input folders |
| `process_files` | Extracts structured data from each file — uses vision for PDFs/images, deterministic parsing for CSV/JSON |
| `deduplicate_folders` | Detects duplicate PO or invoice numbers within the current batch and keeps only the first occurrence |
| `check_existing_records` | Queries the database for already-existing IDs and skips any that are already present |
| `validate_records` | Validates every extracted record against the Pydantic schema, including an explicit check that the PO/invoice number is not missing or empty |
| `write_to_db` | Writes all validated records to Supabase |

If nothing new is written (all files were duplicates or all failed), the pipeline stops before Stage 2.

### Tools

#### ScanFolder
No LLM. Iterates the given directory, checks file extensions, and returns a list of file paths with their detected types. Supported: `.pdf`, `.png`, `.jpg`, `.csv`, `.json`.

#### ReadFile
No LLM. Reads a file from disk and prepares it for the next step:
- PDFs, PNGs, JPGs → read as binary and encoded to base64 (required format for the Claude vision API)
- CSVs, JSONs → read as plain text (UTF-8)

#### ExtractWithVision
**Uses LLM (Claude).** Called for PDFs, PNGs, and JPGs. Sends the base64-encoded document to Claude along with a system prompt that defines the expected output schema.

Key prompt instructions:
- Return only valid JSON matching the PurchaseOrder or Invoice Pydantic schema
- Extract every visible line item
- Use YYYY-MM-DD for all dates
- **Only populate the `currency` field if it is explicitly written on the document** — do not infer currency from symbols like `$` or `£`. Set to `null` if not stated.
- If a field is unclear, make a best-effort guess and note it in the `notes` field

#### ParseStructured
No LLM. Deterministic parsing for CSV and JSON files.

- **JSON:** passes through directly, appending `source_file`
- **CSV:** handles a two-section format — a metadata block (key-value pairs) above a blank line, and a tabular line items block below it. The metadata block is parsed with `csv.reader`, the line items block with `csv.DictReader`.
  - Currency is read from the metadata if present; otherwise left as `null`
  - Date is read from the metadata if present; otherwise left as `""` (empty string, caught later by pre-validation)
  - **PO/invoice number must be explicitly present in the metadata.** If the field is absent or empty, `ParseStructured` returns an error and the file is rejected — it does not fall back to the filename.

#### WriteToSupabase
No LLM. Inserts a single record into `purchase_orders` or `invoices`. Serialises `line_items` from a Python list to a JSON string before writing (Supabase stores it as a text column).

#### QuerySupabase
No LLM. Reads all records from a Supabase table with optional equality filters. Parses `line_items` back from a JSON string into a Python list on read.

---

## Stage 2: Discrepancy Agent

**File:** `discrepancy_agent.py`

Loads all POs and invoices from the database, groups invoices by their referenced PO number, runs pre-validation checks, calls an LLM to compare each matched pair, and writes the results back to Supabase.

### Steps

| Step | What it does |
|------|-------------|
| `fetch_data` | Fetches all records from `purchase_orders` and `invoices` tables |
| `match_pairs` | Groups invoices by PO number; flags orphan invoices; flags unmatched POs |
| `compare_fields` | Pre-validates each invoice, merges split invoices, calls LLM comparison |
| `write_results` | Writes all match results to the `match_results` table |

### Orphan detection

During `match_pairs`, every invoice's `po_number` field is checked against the set of all known PO numbers in the database. Two orphan cases are handled:
- **Non-existent PO reference** — the invoice has a `po_number` value but no matching PO exists
- **Missing PO number** — the invoice has an empty `po_number` field; flagged as "no PO number specified"

No comparison is attempted for orphan invoices.

### Pre-validation checks (deterministic, before LLM)

Three checks run on every invoice before the LLM is called, in this order:

**1. Missing date check**
An invoice must have a valid, parseable date. If the date field is absent or cannot be parsed, the invoice is excluded from comparison and a `missing_field` discrepancy is recorded. If all invoices for a PO are excluded, the LLM comparison is skipped entirely.

The date parser tries multiple formats in order: `YYYY-MM-DD`, `MM/DD/YYYY`, `DD/MM/YYYY`, `DD-MM-YYYY`.

**2. Date continuity check**
An invoice cannot logically be dated before the PO it references — a supplier cannot invoice for goods before a purchase order has been raised. If the invoice date is earlier than the PO date, the invoice is excluded and a `date_continuity_error` discrepancy is recorded.

**3. Currency check**
The PO and invoice must both have an explicit currency, and they must match. This check runs once per PO (not once per invoice) to avoid duplicate reports when a PO has multiple split invoices. Three failure cases:
- PO has no currency specified → flagged
- Invoice has no currency specified → flagged
- Both specify a currency but they differ → flagged

### Split invoice merging

A single PO may be fulfilled by multiple invoices (e.g. partial shipments). All invoices referencing the same PO number are merged into a single combined document before comparison. Line items are collected from all invoices (renumbered sequentially), invoice numbers are concatenated, and totals are summed. The LLM then sees one unified view to compare against the PO.

### Tools

#### QuerySupabase
Same tool as the preprocessing agent. Used here to load all POs and invoices at the start of the discrepancy check.

#### CompareDocuments
**Uses LLM (Claude).** The core comparison tool. Sends the normalised PO and combined invoice as JSON to Claude with a system prompt defining the auditor rules:

1. **Vendor name** — case-insensitive and punctuation-insensitive (e.g. "Ltd" and "Ltd." are the same). Any actual word difference is a mismatch — including different legal entity suffixes (e.g. "Ltd" vs "LLC", "Inc" vs "Corp").
2. **Line item descriptions** — matched by content, not by line number or position. The same items may appear in a different order on the invoice.
3. **Quantity** — must match exactly per item.
4. **Unit price** — must match exactly per item.
5. **Line total correctness** — each line total must equal quantity × unit price arithmetically. Even small rounding differences are flagged.
6. **Missing items** — items on the PO with no counterpart on the invoice.
7. **Extra items** — items on the invoice with no counterpart on the PO (overbilling).
8. **Grand total** — invoice total must equal the sum of all line totals.
9. **Missing fields** — any line item where description is blank, quantity is 0, or unit price is 0 is flagged as `missing_field`. If a field is flagged as missing, it is not also flagged as a price or quantity mismatch — `missing_field` takes precedence.
10. **Currency** — explicitly excluded from LLM checks. Currency is handled by the pre-validation step to avoid duplicate reports.

The prompt instructs the LLM to start its response with `[` and return only a JSON array. If the LLM returns a text preamble or explanation, the response handler searches for a `[...]` block using regex and extracts it. If no JSON array is found, it defaults to `[]` (no discrepancies).

Results are either `full_match` (empty discrepancy array) or `mismatch` (one or more discrepancies). There is no partial match status.

#### WriteMatchResults
No LLM. Writes all match result records to the `match_results` table in Supabase.

---

## Schemas

**File:** `schemas.py`

### LineItem
A single line on a PO or invoice.

| Field | Type | Description |
|-------|------|-------------|
| `line_number` | int | Position on the document (1-indexed) |
| `description` | str | Item description as written |
| `quantity` | float | Number of units |
| `unit_price` | float | Price per unit |
| `total` | float | Line total (quantity × unit_price) |

### PurchaseOrder

| Field | Type | Description |
|-------|------|-------------|
| `po_number` | str | Unique PO identifier — must be explicitly present, never inferred from filename |
| `vendor_name` | str | Supplier name |
| `date` | str | PO date (YYYY-MM-DD) |
| `line_items` | list[LineItem] | All line items |
| `total_amount` | float | Grand total |
| `currency` | str or null | Currency code — null if not explicitly stated on document |
| `source_file` | str | Original filename |
| `notes` | str | Additional notes or terms |

### Invoice
Same fields as PurchaseOrder, plus:

| Field | Type | Description |
|-------|------|-------------|
| `invoice_number` | str | Unique invoice identifier — must be explicitly present, never inferred from filename |
| `po_number` | str | PO number this invoice references |

### DiscrepancyType (enum)

| Value | Meaning |
|-------|---------|
| `price_mismatch` | Unit price differs between PO and invoice |
| `quantity_mismatch` | Quantity differs |
| `title_mismatch` | Item description differs |
| `missing_on_invoice` | PO line item has no counterpart on the invoice |
| `extra_on_invoice` | Invoice line item has no counterpart on the PO |
| `total_mismatch` | Line total or grand total does not match |
| `vendor_mismatch` | Vendor name differs (beyond capitalisation/punctuation) |
| `currency_mismatch` | Currencies differ, or currency missing on one document |
| `date_continuity_error` | Invoice is dated before the PO |
| `rounding_error` | Line total does not equal quantity × unit price |
| `missing_field` | A required field (description, quantity, unit price, date) is blank or zero |

### MatchStatus (enum)

| Value | Meaning |
|-------|---------|
| `full_match` | No discrepancies found |
| `mismatch` | One or more discrepancies found |
| `unmatched` | PO has no corresponding invoice in the system |

---

## Test Scenarios

All scenarios are generated by `generate_test_data.py` and stored in `data/purchase_orders/` and `data/invoices/`.

---

### Scenario 1 — Perfect match with dirty data
**Files:** `PO-001.csv` → `INV-1001.csv`, `INV-1002.csv`, `INV-1003.csv`
**Expected result:** Full match

PO-001 has three line items, each covered by a separate invoice (split shipments). The three invoices are merged before comparison. Two intentional dirty data points: INV-1001 uses `03/15/2025` instead of `2025-03-15` — the date parser tries multiple formats and handles it. INV-1002 has a trailing space in the vendor name — the LLM treats whitespace differences as acceptable.

---

### Scenario 2 — Price mismatch + missing currency on PO
**Files:** `PO-002.pdf` → `INV-2001.json` (wrong price), `INV-2002.json` (correct)
**Expected result:** Mismatch — `currency_mismatch`, `price_mismatch`, `total_mismatch` (x2)

The PDF deliberately omits the Currency field. The vision extraction prompt instructs the LLM not to infer currency from `$` symbols, so the PO is stored with `currency: null`. The pre-validation currency check flags this once. INV-2001 also charges $35/unit instead of $32, cascading into a wrong line total and wrong grand total.

---

### Scenario 3 — Quantity mismatch, all-caps vendor
**Files:** `PO-003.json` → `INV-3001.png` (wrong qty), `INV-3002.png` (correct)
**Expected result:** Mismatch — `quantity_mismatch`, `total_mismatch` (x2)

INV-3001 delivered 350 units instead of 400. Both PNG invoices display the vendor in all-caps — the LLM treats capitalisation differences as acceptable. The quantity difference cascades into wrong line and grand totals.

---

### Scenario 4 — Missing invoice line
**Files:** `PO-004.csv` → `INV-4001.pdf`, `INV-4002.pdf`
**Expected result:** Mismatch — `missing_on_invoice`, `total_mismatch`

The PO has three line items; only the first two were invoiced. After merging, the LLM matches by description and identifies King Crab Clusters has no counterpart. The PO CSV contains an email and phone number in the notes field — triggers a PII warning but does not affect extraction.

---

### Scenario 5 — Description mismatch
**Files:** `PO-005.png` → `INV-5001.csv`
**Expected result:** Mismatch — `title_mismatch`

"Fresh Sea Bass Fillets" on the PO vs "European Seabass Portions" on the invoice. Quantity, price, and total are identical. The LLM determines these are different products. The PO PNG shows the price as "$41" without decimal places — vision extraction normalises this to 41.00.

---

### Scenario 6 — Extra item on invoice (overbilling)
**Files:** `PO-006.json` → `INV-6001.csv`
**Expected result:** Mismatch — `extra_on_invoice`, `total_mismatch`

The invoice includes both correct lines plus a "Handling & Cold-Chain Packaging Fee" ($350) not on the PO. The LLM flags the extra line. The inflated grand total is also flagged.

---

### Scenario 7 — Vendor name mismatch (legal entity suffix)
**Files:** `PO-007.csv` → `INV-7001.json`
**Expected result:** Mismatch — `vendor_mismatch`

"Faroe Islands Fisheries Ltd" vs "Faroe Islands Fisheries LLC". All line items identical. The LLM rule: capitalisation and punctuation differences are acceptable, but any actual word difference is a mismatch. "Ltd" and "LLC" are different words denoting different legal entities.

---

### Scenario 8 — Invoice predates PO
**Files:** `PO-008.pdf` → `INV-8001.pdf`
**Expected result:** Mismatch — `date_continuity_error`

INV-8001 is dated 2025-03-10; PO-008 is dated 2025-03-15. Caught deterministically — the pre-validation date continuity check finds the invoice is earlier and excludes it. The LLM comparison is skipped entirely.

---

### Scenario 9 — Currency mismatch
**Files:** `PO-009.csv` (USD) → `INV-9001.csv` (EUR)
**Expected result:** Mismatch — `currency_mismatch`

Caught deterministically by the pre-validation currency check. The LLM is told not to flag currency differences to prevent a duplicate report.

---

### Scenario 10 — Rounding discrepancy
**Files:** `PO-010.json` → `INV-10001.json`
**Expected result:** Mismatch — `rounding_error`, `total_mismatch`

7 × $14.29 = $100.03 exactly; the vendor rounded to $100.00. The LLM verifies every line total arithmetically and flags the $0.03 gap. The grand total shortfall is also flagged. Note: the LLM occasionally labels the line-level discrepancy as `total_mismatch` instead of `rounding_error` due to model variability — the value is always caught regardless.

---

### Scenario 11 — Duplicate invoice in folder
**Files:** `PO-011.csv` → `INV-11001.csv` + `INV-11001-duplicate.csv`
**Expected result:** Folder duplicate flagged; full match after deduplication

Two files share the same `invoice_number`. The preprocessing deduplication step tracks seen invoice numbers and flags the second file, skipping it. Only one copy is written to the database. The comparison finds a full match.

---

### Scenario 12 — Line items in different order
**Files:** `PO-012.json` → `INV-12001.json`
**Expected result:** Full match

PO lists items A, B, C; invoice lists C, A, B. The LLM matches by description content, not line number. All items are found and verified correctly.

---

### Scenario 13 — Missing unit price on invoice
**Files:** `PO-013.json` → `INV-13001.json`
**Expected result:** Mismatch — `missing_field`, `total_mismatch`

The invoice JSON has `unit_price: 0` on the Razor Clams line. Zero passes Pydantic validation and is written to Supabase normally. The LLM catches it as `missing_field` — a value of 0 for price is not valid on a real invoice line. The grand total shortfall is also flagged. `missing_field` takes precedence; `price_mismatch` is not additionally raised for the same field.

---

### Scenario 14 — Missing quantity on invoice
**Files:** `PO-014.csv` → `INV-14001.csv`
**Expected result:** Mismatch — `missing_field`

The invoice CSV has `quantity: 0` on the Barramundi line. Same flow as Scenario 13 — zero passes validation, the LLM catches it as `missing_field`.

---

### Scenario 15 — Missing item description
**Files:** `PO-015.json` → `INV-15001.json`
**Expected result:** Mismatch — `missing_field`

The invoice JSON has `description: ""` on line 2. An empty string passes Pydantic validation. The LLM sees the blank description and flags it as `missing_field`.

---

### Scenario 16 — Missing date on invoice
**Files:** `PO-016.csv` → `INV-16001.csv`
**Expected result:** Mismatch — `missing_field`

The invoice CSV has no date field in its metadata block. `ParseStructured` sets `date: ""`. The pre-validation missing-date check runs first — `_parse_date("")` returns None, confirming no valid date. The invoice is excluded from comparison and a `missing_field` discrepancy is recorded. The LLM is never called.

---

### Scenario 17 — Missing PO number on invoice (orphan)
**File:** `INV-17001.csv` (po_number: "")
**Expected result:** Flagged as orphan — "no PO number specified"

The invoice CSV has `po_number: ""`. The empty string does not match any real PO number, so the invoice falls into the orphan bucket. The agent recognises the empty string and prints a specific message rather than "references non-existent PO".

---

### Scenario 18 — Missing invoice number (rejected in preprocessing)
**File:** `INV-18001.csv` (no invoice_number field)
**Expected result:** Extraction error — not written to DB, not compared

The CSV has no `invoice_number` key in its metadata block. `ParseStructured` checks for the ID explicitly and returns an error: "Invoice number is missing from INV-18001.csv". The file is added to the preprocessing errors list and never reaches validation, deduplication, or the database. Previously, the pipeline would silently assign the filename stem as the ID — this is now treated as an error.

---

### Scenario 19 — Missing PO number on PO (rejected in preprocessing)
**File:** `PO-bad.csv` (no po_number field)
**Expected result:** Extraction error — not written to DB

Same as Scenario 18 but on the PO side. `ParseStructured` finds no `po_number` field and returns an error immediately. The file is skipped entirely.

---

### Orphan invoice — non-existent PO reference
**File:** `INV-9901.csv` (references `PO-999`)
**Expected result:** Flagged as orphan, no comparison run

INV-9901 references PO-999, which does not exist in the database. During matching, the agent checks every invoice's `po_number` against the set of all known PO numbers. PO-999 is not found. The invoice is collected as an orphan and listed in a dedicated section of the audit report.

---

## Where LLMs are used

| Step | LLM | Reason |
|------|-----|--------|
| Extract PDF / PNG / JPG | Yes | Unstructured visual content — requires vision |
| Parse CSV / JSON | No | Already structured — deterministic parsing |
| Missing date check | No | Simple string/parse check |
| Date continuity check | No | Simple date arithmetic |
| Currency check | No | Simple string comparison |
| Compare PO vs Invoice | Yes | Semantic matching (descriptions, vendor names) and arithmetic verification |
| All database reads/writes | No | Pure I/O |

---

## Project File Structure

```
po_matcher/
├── run_pipeline.py          # CLI entry point — runs both agents in sequence
├── app.py                   # Streamlit frontend
├── preprocessing_agent.py   # Stage 1 agent
├── discrepancy_agent.py     # Stage 2 agent
├── tools.py                 # All tools used by both agents
├── schemas.py               # Pydantic models (PurchaseOrder, Invoice, MatchResult)
├── generate_test_data.py    # Generates all test PO and invoice files
├── requirements.txt         # Python dependencies
├── .env                     # API keys (not committed)
├── .gitignore
├── DOCUMENTATION.md         # This file
├── agent_scaffold/          # Shared agent framework (BaseAgent, AgentRunner, etc.)
│   ├── core/
│   └── shared_tools/
└── data/
    ├── purchase_orders/     # Input PO files
    └── invoices/            # Input invoice files
```
