"""
Generate sample PO and Invoice files for testing.
Creates files across all supported formats (CSV, JSON, PDF, PNG)
covering 13 scenarios including edge cases and intentionally dirty data.
"""

import csv
import json
import os
from pathlib import Path
from io import BytesIO

from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.lib import colors
from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle

from PIL import Image, ImageDraw, ImageFont


OUT_PO = Path("data/purchase_orders")
OUT_INV = Path("data/invoices")
OUT_PO.mkdir(parents=True, exist_ok=True)
OUT_INV.mkdir(parents=True, exist_ok=True)


# ═══════════════════════════════════════════════════════════════════
#  HELPERS
# ═══════════════════════════════════════════════════════════════════

def make_pdf(filepath, title, header_info, columns, rows, total):
    doc = SimpleDocTemplate(filepath, pagesize=A4, topMargin=20*mm, bottomMargin=20*mm)
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle("DocTitle", parent=styles["Heading1"], fontSize=18, spaceAfter=6)
    normal = styles["Normal"]

    elements = []
    elements.append(Paragraph(title, title_style))
    elements.append(Spacer(1, 4*mm))

    for key, val in header_info.items():
        elements.append(Paragraph(f"<b>{key}:</b> {val}", normal))
    elements.append(Spacer(1, 6*mm))

    table_data = [columns] + rows + [["", "", "", "<b>TOTAL</b>", f"<b>${total:,.2f}</b>"]]
    table_data_p = [[Paragraph(str(c), normal) for c in row] for row in table_data]

    t = Table(table_data_p, colWidths=[30*mm, 70*mm, 25*mm, 25*mm, 30*mm])
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#2E5090")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTSIZE", (0, 0), (-1, -1), 9),
        ("GRID", (0, 0), (-1, -2), 0.5, colors.grey),
        ("LINEABOVE", (0, -1), (-1, -1), 1, colors.black),
        ("ALIGN", (2, 0), (-1, -1), "RIGHT"),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
    ]))
    elements.append(t)
    doc.build(elements)


def make_image(filepath, title, header_lines, columns, rows, total):
    W, H = 800, 200 + len(rows) * 40 + 120
    img = Image.new("RGB", (W, H), "white")
    draw = ImageDraw.Draw(img)

    try:
        font_title = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 22)
        font_header = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 13)
        font_table = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 12)
        font_bold = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 12)
    except OSError:
        font_title = ImageFont.load_default()
        font_header = font_table = font_bold = font_title

    y = 20
    draw.text((30, y), title, fill="#2E5090", font=font_title)
    y += 40
    for line in header_lines:
        draw.text((30, y), line, fill="black", font=font_header)
        y += 22
    y += 10

    col_x = [30, 80, 420, 530, 630]
    draw.rectangle([25, y - 4, W - 25, y + 24], fill="#2E5090")
    for i, col in enumerate(columns):
        draw.text((col_x[i], y), col, fill="white", font=font_bold)
    y += 32

    for row in rows:
        for i, cell in enumerate(row):
            draw.text((col_x[i], y), str(cell), fill="black", font=font_table)
        y += 32
        draw.line([(25, y - 8), (W - 25, y - 8)], fill="#cccccc", width=1)

    y += 10
    draw.line([(25, y), (W - 25, y)], fill="black", width=2)
    y += 8
    draw.text((col_x[3], y), "TOTAL:", fill="black", font=font_bold)
    draw.text((col_x[4], y), f"${total:,.2f}", fill="black", font=font_bold)

    img.save(filepath)


def make_csv(filepath, header_meta, columns, rows):
    with open(filepath, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        for key, val in header_meta.items():
            writer.writerow([key, val])
        writer.writerow([])
        writer.writerow(columns)
        for row in rows:
            writer.writerow(row)


def make_json(filepath, data):
    with open(filepath, "w") as f:
        json.dump(data, f, indent=2)


# ═══════════════════════════════════════════════════════════════════
#  SCENARIO 1: PERFECT MATCH
#  PO-001 (CSV) → INV-1001, INV-1002, INV-1003 (CSV)
#  Dirty: INV-1001 uses non-standard date format MM/DD/YYYY
#         INV-1002 has a trailing space in vendor name
# ═══════════════════════════════════════════════════════════════════

print("Scenario 1: Perfect match (CSV -> CSV) [dirty: date format, vendor whitespace]")

make_csv(
    OUT_PO / "PO-001.csv",
    header_meta={"po_number": "PO-001", "vendor_name": "Nordic Seafood Exports AS", "date": "2025-03-01", "currency": "USD"},
    columns=["line_number", "description", "quantity", "unit_price", "total"],
    rows=[
        [1, "Atlantic Salmon Fillets (5kg box)", 200, 45.00, 9000.00],
        [2, "Norwegian Mackerel (2kg pack)", 150, 18.50, 2775.00],
        [3, "Yellowfin Tuna Steaks (1kg vacuum pack)", 100, 62.00, 6200.00],
    ],
)

# INV-1001: non-standard date format (dirty)
make_csv(
    OUT_INV / "INV-1001.csv",
    header_meta={"invoice_number": "INV-1001", "po_number": "PO-001", "vendor_name": "Nordic Seafood Exports AS", "date": "03/15/2025", "currency": "USD"},
    columns=["line_number", "description", "quantity", "unit_price", "total"],
    rows=[[1, "Atlantic Salmon Fillets (5kg box)", 200, 45.00, 9000.00]],
)

# INV-1002: trailing space in vendor name (dirty)
make_csv(
    OUT_INV / "INV-1002.csv",
    header_meta={"invoice_number": "INV-1002", "po_number": "PO-001", "vendor_name": "Nordic Seafood Exports AS ", "date": "2025-03-15", "currency": "USD"},
    columns=["line_number", "description", "quantity", "unit_price", "total"],
    rows=[[2, "Norwegian Mackerel (2kg pack)", 150, 18.50, 2775.00]],
)

# INV-1003: clean
make_csv(
    OUT_INV / "INV-1003.csv",
    header_meta={"invoice_number": "INV-1003", "po_number": "PO-001", "vendor_name": "Nordic Seafood Exports AS", "date": "2025-03-15", "currency": "USD"},
    columns=["line_number", "description", "quantity", "unit_price", "total"],
    rows=[[3, "Yellowfin Tuna Steaks (1kg vacuum pack)", 100, 62.00, 6200.00]],
)


# ═══════════════════════════════════════════════════════════════════
#  SCENARIO 2: PRICE MISMATCH
#  PO-002 (PDF) → INV-2001 (JSON, wrong price), INV-2002 (JSON, correct)
#  Dirty: PO PDF omits the Currency field from header
#         INV-2001 description has a double space
# ═══════════════════════════════════════════════════════════════════

print("Scenario 2: Price mismatch (PDF -> JSON) [dirty: missing currency, double space]")

# PO: no Currency field in header (dirty)
make_pdf(
    str(OUT_PO / "PO-002.pdf"),
    title="PURCHASE ORDER",
    header_info={"PO Number": "PO-002", "Vendor": "Thai Ocean Trading Co.", "Date": "2025-03-05"},
    columns=["#", "Description", "Qty", "Unit Price", "Total"],
    rows=[
        ["1", "Tiger Prawns (1kg bag, 16/20 count)", "500", "$32.00", "$16,000.00"],
        ["2", "Black Tiger Shrimp (500g pack, head-on)", "300", "$28.50", "$8,550.00"],
    ],
    total=24550.00,
)

# INV-2001: price wrong, double space in description (dirty)
make_json(OUT_INV / "INV-2001.json", {
    "invoice_number": "INV-2001", "po_number": "PO-002", "vendor_name": "Thai Ocean Trading Co.",
    "date": "2025-03-18", "currency": "USD",
    "line_items": [{"line_number": 1, "description": "Tiger Prawns  (1kg bag, 16/20 count)", "quantity": 500, "unit_price": 35.00, "total": 17500.00}],
    "total_amount": 17500.00,
    "notes": "Price adjusted per revised supplier quote dated 2025-03-10",
})

make_json(OUT_INV / "INV-2002.json", {
    "invoice_number": "INV-2002", "po_number": "PO-002", "vendor_name": "Thai Ocean Trading Co.",
    "date": "2025-03-18", "currency": "USD",
    "line_items": [{"line_number": 2, "description": "Black Tiger Shrimp (500g pack, head-on)", "quantity": 300, "unit_price": 28.50, "total": 8550.00}],
    "total_amount": 8550.00,
})


# ═══════════════════════════════════════════════════════════════════
#  SCENARIO 3: QUANTITY MISMATCH
#  PO-003 (JSON) → INV-3001 (PNG, wrong qty), INV-3002 (PNG, correct)
#  Dirty: PNG invoices show vendor in all-caps vs mixed-case on PO
# ═══════════════════════════════════════════════════════════════════

print("Scenario 3: Quantity mismatch (JSON -> PNG) [dirty: vendor capitalisation]")

make_json(OUT_PO / "PO-003.json", {
    "po_number": "PO-003", "vendor_name": "Iceland Fresh Fish Ltd", "date": "2025-03-08", "currency": "USD",
    "line_items": [
        {"line_number": 1, "description": "Pacific Cod Loins (2kg box, skinless)", "quantity": 400, "unit_price": 22.00, "total": 8800.00},
        {"line_number": 2, "description": "Alaskan Pollock Fillets (1kg pack, boneless)", "quantity": 250, "unit_price": 15.75, "total": 3937.50},
    ],
    "total_amount": 12737.50,
})

# All-caps vendor on PNG (dirty)
make_image(
    str(OUT_INV / "INV-3001.png"),
    title="INVOICE",
    header_lines=["Invoice Number: INV-3001", "PO Reference: PO-003", "Vendor: ICELAND FRESH FISH LTD", "Date: 2025-03-20", "Currency: USD"],
    columns=["#", "Description", "Qty", "Unit Price", "Total"],
    rows=[["1", "Pacific Cod Loins (2kg box, skinless)", "350", "$22.00", "$7,700.00"]],
    total=7700.00,
)

make_image(
    str(OUT_INV / "INV-3002.png"),
    title="INVOICE",
    header_lines=["Invoice Number: INV-3002", "PO Reference: PO-003", "Vendor: ICELAND FRESH FISH LTD", "Date: 2025-03-20", "Currency: USD"],
    columns=["#", "Description", "Qty", "Unit Price", "Total"],
    rows=[["2", "Alaskan Pollock Fillets (1kg pack, boneless)", "250", "$15.75", "$3,937.50"]],
    total=3937.50,
)


# ═══════════════════════════════════════════════════════════════════
#  SCENARIO 4: MISSING INVOICE LINE
#  PO-004 (CSV) → INV-4001 (PDF), INV-4002 (PDF) — line 3 has no invoice
#  Dirty: PO CSV header contains a messy freetext notes field
# ═══════════════════════════════════════════════════════════════════

print("Scenario 4: Missing invoice line (CSV -> PDF) [dirty: freetext notes in header]")

make_csv(
    OUT_PO / "PO-004.csv",
    header_meta={
        "po_number": "PO-004",
        "vendor_name": "Bering Sea Crab Company",
        "date": "2025-03-10",
        "currency": "USD",
        "notes": "URGENT - Q1 close deadline. Contact: j.smith@beringcrab.com / +1-907-555-0142",
    },
    columns=["line_number", "description", "quantity", "unit_price", "total"],
    rows=[
        [1, "Blue Swimming Crab Meat (454g tin, lump)", 200, 38.00, 7600.00],
        [2, "Snow Crab Legs (2kg cluster pack)", 120, 55.00, 6600.00],
        [3, "King Crab Clusters (1.5kg, split legs)", 80, 92.00, 7360.00],
    ],
)

make_pdf(
    str(OUT_INV / "INV-4001.pdf"),
    title="INVOICE",
    header_info={"Invoice Number": "INV-4001", "PO Reference": "PO-004", "Vendor": "Bering Sea Crab Company", "Date": "2025-03-22", "Currency": "USD"},
    columns=["#", "Description", "Qty", "Unit Price", "Total"],
    rows=[["1", "Blue Swimming Crab Meat (454g tin, lump)", "200", "$38.00", "$7,600.00"]],
    total=7600.00,
)

make_pdf(
    str(OUT_INV / "INV-4002.pdf"),
    title="INVOICE",
    header_info={"Invoice Number": "INV-4002", "PO Reference": "PO-004", "Vendor": "Bering Sea Crab Company", "Date": "2025-03-22", "Currency": "USD"},
    columns=["#", "Description", "Qty", "Unit Price", "Total"],
    rows=[["2", "Snow Crab Legs (2kg cluster pack)", "120", "$55.00", "$6,600.00"]],
    total=6600.00,
)


# ═══════════════════════════════════════════════════════════════════
#  SCENARIO 5: DESCRIPTION MISMATCH
#  PO-005 (PNG) → INV-5001 (CSV, different item name)
#  Dirty: PNG shows price as "$41" without decimal places
# ═══════════════════════════════════════════════════════════════════

print("Scenario 5: Description mismatch (PNG -> CSV) [dirty: price formatting]")

make_image(
    str(OUT_PO / "PO-005.png"),
    title="PURCHASE ORDER",
    header_lines=["PO Number: PO-005", "Vendor: Mediterranean Catch SRL", "Date: 2025-03-12", "Currency: USD"],
    columns=["#", "Description", "Qty", "Unit Price", "Total"],
    rows=[["1", "Fresh Sea Bass Fillets (whole, 1-2kg)", "180", "$41", "$7,380"]],
    total=7380.00,
)

make_csv(
    OUT_INV / "INV-5001.csv",
    header_meta={"invoice_number": "INV-5001", "po_number": "PO-005", "vendor_name": "Mediterranean Catch SRL", "date": "2025-03-24", "currency": "USD"},
    columns=["line_number", "description", "quantity", "unit_price", "total"],
    rows=[[1, "European Seabass Portions (whole, 1-2kg)", 180, 41.00, 7380.00]],
)


# ═══════════════════════════════════════════════════════════════════
#  SCENARIO 6: EXTRA ITEMS ON INVOICE (OVERBILLING)
#  PO-006 (JSON) → INV-6001 (CSV)
#  Invoice has a line item that does not appear on the PO.
# ═══════════════════════════════════════════════════════════════════

print("Scenario 6: Extra items on invoice / overbilling (JSON -> CSV)")

make_json(OUT_PO / "PO-006.json", {
    "po_number": "PO-006", "vendor_name": "Atlantic Shellfish Co.", "date": "2025-03-03", "currency": "USD",
    "line_items": [
        {"line_number": 1, "description": "Whole Lobster Tails (170g, frozen)", "quantity": 150, "unit_price": 28.00, "total": 4200.00},
        {"line_number": 2, "description": "Sea Scallops (500g, dry-packed)", "quantity": 200, "unit_price": 22.50, "total": 4500.00},
    ],
    "total_amount": 8700.00,
})

make_csv(
    OUT_INV / "INV-6001.csv",
    header_meta={"invoice_number": "INV-6001", "po_number": "PO-006", "vendor_name": "Atlantic Shellfish Co.", "date": "2025-03-17", "currency": "USD"},
    columns=["line_number", "description", "quantity", "unit_price", "total"],
    rows=[
        [1, "Whole Lobster Tails (170g, frozen)", 150, 28.00, 4200.00],
        [2, "Sea Scallops (500g, dry-packed)", 200, 22.50, 4500.00],
        [3, "Handling & Cold-Chain Packaging Fee", 1, 350.00, 350.00],  # NOT on PO
    ],
)


# ═══════════════════════════════════════════════════════════════════
#  SCENARIO 7: VENDOR NAME MISMATCH
#  PO-007 (CSV) → INV-7001 (JSON)
#  PO and invoice reference the same PO number but different vendor names.
# ═══════════════════════════════════════════════════════════════════

print("Scenario 7: Vendor name mismatch (CSV -> JSON)")

make_csv(
    OUT_PO / "PO-007.csv",
    header_meta={"po_number": "PO-007", "vendor_name": "Faroe Islands Fisheries Ltd", "date": "2025-03-06", "currency": "USD"},
    columns=["line_number", "description", "quantity", "unit_price", "total"],
    rows=[
        [1, "Atlantic Halibut Portions (1kg, skin-on)", 300, 34.00, 10200.00],
        [2, "Smoked Haddock Fillets (500g, natural smoke)", 200, 19.50, 3900.00],
    ],
)

make_json(OUT_INV / "INV-7001.json", {
    "invoice_number": "INV-7001", "po_number": "PO-007",
    "vendor_name": "Faroe Islands Fisheries LLC",  # Different legal entity suffix
    "date": "2025-03-19", "currency": "USD",
    "line_items": [
        {"line_number": 1, "description": "Atlantic Halibut Portions (1kg, skin-on)", "quantity": 300, "unit_price": 34.00, "total": 10200.00},
        {"line_number": 2, "description": "Smoked Haddock Fillets (500g, natural smoke)", "quantity": 200, "unit_price": 19.50, "total": 3900.00},
    ],
    "total_amount": 14100.00,
})


# ═══════════════════════════════════════════════════════════════════
#  SCENARIO 8: INVOICE PREDATES PO (TEMPORAL IMPOSSIBILITY)
#  PO-008 (PDF) → INV-8001 (PDF)
#  Invoice is dated before the PO — logically impossible.
# ═══════════════════════════════════════════════════════════════════

print("Scenario 8: Invoice predates PO (PDF -> PDF)")

make_pdf(
    str(OUT_PO / "PO-008.pdf"),
    title="PURCHASE ORDER",
    header_info={"PO Number": "PO-008", "Vendor": "North Sea Catch AS", "Date": "2025-03-15", "Currency": "USD"},
    columns=["#", "Description", "Qty", "Unit Price", "Total"],
    rows=[
        ["1", "Wild Atlantic Cod (whole, 2-3kg)", "500", "$14.00", "$7,000.00"],
        ["2", "Smoked Salmon Sides (1.2kg, long-cure)", "100", "$48.00", "$4,800.00"],
    ],
    total=11800.00,
)

make_pdf(
    str(OUT_INV / "INV-8001.pdf"),
    title="INVOICE",
    header_info={"Invoice Number": "INV-8001", "PO Reference": "PO-008", "Vendor": "North Sea Catch AS", "Date": "2025-03-10", "Currency": "USD"},
    columns=["#", "Description", "Qty", "Unit Price", "Total"],
    rows=[
        ["1", "Wild Atlantic Cod (whole, 2-3kg)", "500", "$14.00", "$7,000.00"],
        ["2", "Smoked Salmon Sides (1.2kg, long-cure)", "100", "$48.00", "$4,800.00"],
    ],
    total=11800.00,
)


# ═══════════════════════════════════════════════════════════════════
#  SCENARIO 9: CURRENCY MISMATCH
#  PO-009 (CSV, USD) → INV-9001 (CSV, EUR)
# ═══════════════════════════════════════════════════════════════════

print("Scenario 9: Currency mismatch (CSV USD -> CSV EUR)")

make_csv(
    OUT_PO / "PO-009.csv",
    header_meta={"po_number": "PO-009", "vendor_name": "Iberian Seafood Partners SL", "date": "2025-03-07", "currency": "USD"},
    columns=["line_number", "description", "quantity", "unit_price", "total"],
    rows=[
        [1, "Octopus (cleaned, 1kg portions)", 120, 18.00, 2160.00],
        [2, "Squid Tubes (500g, IQF)", 250, 9.50, 2375.00],
    ],
)

make_csv(
    OUT_INV / "INV-9001.csv",
    header_meta={"invoice_number": "INV-9001", "po_number": "PO-009", "vendor_name": "Iberian Seafood Partners SL", "date": "2025-03-21", "currency": "EUR"},
    columns=["line_number", "description", "quantity", "unit_price", "total"],
    rows=[
        [1, "Octopus (cleaned, 1kg portions)", 120, 18.00, 2160.00],
        [2, "Squid Tubes (500g, IQF)", 250, 9.50, 2375.00],
    ],
)


# ═══════════════════════════════════════════════════════════════════
#  SCENARIO 10: ROUNDING DISCREPANCY
#  PO-010 (JSON) → INV-10001 (JSON)
#  Invoice line total is rounded differently from qty × unit_price.
# ═══════════════════════════════════════════════════════════════════

print("Scenario 10: Rounding discrepancy (JSON -> JSON)")

make_json(OUT_PO / "PO-010.json", {
    "po_number": "PO-010", "vendor_name": "Pacific Rim Seafoods Inc.", "date": "2025-03-09", "currency": "USD",
    "line_items": [
        # 7 × $14.29 = $100.03 exactly
        {"line_number": 1, "description": "Yellowtail Amberjack Fillets (1kg, sashimi-grade)", "quantity": 7, "unit_price": 14.29, "total": 100.03},
        {"line_number": 2, "description": "Bluefin Tuna Belly Strips (500g, frozen)", "quantity": 12, "unit_price": 67.50, "total": 810.00},
    ],
    "total_amount": 910.03,
})

make_json(OUT_INV / "INV-10001.json", {
    "invoice_number": "INV-10001", "po_number": "PO-010", "vendor_name": "Pacific Rim Seafoods Inc.",
    "date": "2025-03-23", "currency": "USD",
    "line_items": [
        # Vendor rounded $100.03 down to $100.00
        {"line_number": 1, "description": "Yellowtail Amberjack Fillets (1kg, sashimi-grade)", "quantity": 7, "unit_price": 14.29, "total": 100.00},
        {"line_number": 2, "description": "Bluefin Tuna Belly Strips (500g, frozen)", "quantity": 12, "unit_price": 67.50, "total": 810.00},
    ],
    "total_amount": 910.00,
})


# ═══════════════════════════════════════════════════════════════════
#  SCENARIO 11: DUPLICATE INVOICE IN FOLDER
#  PO-011 (CSV) → INV-11001.csv (valid) + INV-11001-duplicate.csv (same ID)
#  Two files share the same invoice_number — dedup should catch and drop one.
#  After dedup, PO-011 should result in a full match.
# ═══════════════════════════════════════════════════════════════════

print("Scenario 11: Duplicate invoice in folder (CSV -> CSV x2, same invoice_number)")

make_csv(
    OUT_PO / "PO-011.csv",
    header_meta={"po_number": "PO-011", "vendor_name": "Scottish Highlands Salmon Co.", "date": "2025-03-11", "currency": "USD"},
    columns=["line_number", "description", "quantity", "unit_price", "total"],
    rows=[
        [1, "Scottish Farmed Salmon Portions (200g, skin-on)", 500, 12.50, 6250.00],
        [2, "Smoked Trout Fillets (250g, vacuum-packed)", 300, 8.75, 2625.00],
    ],
)

# Valid copy
make_csv(
    OUT_INV / "INV-11001.csv",
    header_meta={"invoice_number": "INV-11001", "po_number": "PO-011", "vendor_name": "Scottish Highlands Salmon Co.", "date": "2025-03-25", "currency": "USD"},
    columns=["line_number", "description", "quantity", "unit_price", "total"],
    rows=[
        [1, "Scottish Farmed Salmon Portions (200g, skin-on)", 500, 12.50, 6250.00],
        [2, "Smoked Trout Fillets (250g, vacuum-packed)", 300, 8.75, 2625.00],
    ],
)

# Duplicate — same invoice_number, different filename (simulates resubmission)
make_csv(
    OUT_INV / "INV-11001-duplicate.csv",
    header_meta={"invoice_number": "INV-11001", "po_number": "PO-011", "vendor_name": "Scottish Highlands Salmon Co.", "date": "2025-03-25", "currency": "USD"},
    columns=["line_number", "description", "quantity", "unit_price", "total"],
    rows=[
        [1, "Scottish Farmed Salmon Portions (200g, skin-on)", 500, 12.50, 6250.00],
        [2, "Smoked Trout Fillets (250g, vacuum-packed)", 300, 8.75, 2625.00],
    ],
)


# ═══════════════════════════════════════════════════════════════════
#  SCENARIO 12: LINE ITEMS IN DIFFERENT ORDER
#  PO-012 (JSON) → INV-12001 (JSON)
#  Invoice lists items in a different sequence to the PO.
#  Matching must be by description, not by line number.
#  Expected result: FULL MATCH
# ═══════════════════════════════════════════════════════════════════

print("Scenario 12: Line items in different order (JSON -> JSON)")

make_json(OUT_PO / "PO-012.json", {
    "po_number": "PO-012", "vendor_name": "Southern Ocean Exports Pty Ltd", "date": "2025-03-13", "currency": "USD",
    "line_items": [
        {"line_number": 1, "description": "King Prawns (800g bag, shell-on)", "quantity": 400, "unit_price": 16.00, "total": 6400.00},
        {"line_number": 2, "description": "Barramundi Fillets (1kg, skin-off)", "quantity": 250, "unit_price": 21.00, "total": 5250.00},
        {"line_number": 3, "description": "Moreton Bay Bugs (whole, 500g)", "quantity": 180, "unit_price": 29.50, "total": 5310.00},
    ],
    "total_amount": 16960.00,
})

make_json(OUT_INV / "INV-12001.json", {
    "invoice_number": "INV-12001", "po_number": "PO-012", "vendor_name": "Southern Ocean Exports Pty Ltd",
    "date": "2025-03-27", "currency": "USD",
    "line_items": [
        # Items in a different order — C, A, B
        {"line_number": 1, "description": "Moreton Bay Bugs (whole, 500g)", "quantity": 180, "unit_price": 29.50, "total": 5310.00},
        {"line_number": 2, "description": "King Prawns (800g bag, shell-on)", "quantity": 400, "unit_price": 16.00, "total": 6400.00},
        {"line_number": 3, "description": "Barramundi Fillets (1kg, skin-off)", "quantity": 250, "unit_price": 21.00, "total": 5250.00},
    ],
    "total_amount": 16960.00,
})


# ═══════════════════════════════════════════════════════════════════
#  ORPHAN INVOICE
#  INV-9901 references PO-999 which does not exist in the system.
#  Expected: flagged as orphan, no comparison run.
# ═══════════════════════════════════════════════════════════════════

print("Orphan invoice: INV-9901 references non-existent PO-999")

make_csv(
    OUT_INV / "INV-9901.csv",
    header_meta={"invoice_number": "INV-9901", "po_number": "PO-999", "vendor_name": "Unknown Supplier", "date": "2025-03-20", "currency": "USD"},
    columns=["line_number", "description", "quantity", "unit_price", "total"],
    rows=[[1, "Mixed Seafood Platter (1kg, assorted)", 50, 35.00, 1750.00]],
)


# ═══════════════════════════════════════════════════════════════════
#  SCENARIO 13: MISSING UNIT PRICE ON INVOICE
#  PO-013 (JSON) → INV-13001 (JSON)
#  One invoice line item has unit_price = 0 (field present but blank/zero).
#  Expected: mismatch — missing_field (unit_price)
# ═══════════════════════════════════════════════════════════════════

print("Scenario 13: Missing unit price on invoice line (JSON -> JSON)")

make_json(OUT_PO / "PO-013.json", {
    "po_number": "PO-013", "vendor_name": "Deep Blue Seafoods Ltd", "date": "2025-04-01", "currency": "USD",
    "line_items": [
        {"line_number": 1, "description": "Dungeness Crab Whole (1.5kg, live-weight)", "quantity": 60, "unit_price": 42.00, "total": 2520.00},
        {"line_number": 2, "description": "Razor Clams (500g, fresh)", "quantity": 120, "unit_price": 11.50, "total": 1380.00},
    ],
    "total_amount": 3900.00,
})

make_json(OUT_INV / "INV-13001.json", {
    "invoice_number": "INV-13001", "po_number": "PO-013", "vendor_name": "Deep Blue Seafoods Ltd",
    "date": "2025-04-14", "currency": "USD",
    "line_items": [
        {"line_number": 1, "description": "Dungeness Crab Whole (1.5kg, live-weight)", "quantity": 60, "unit_price": 42.00, "total": 2520.00},
        # unit_price is 0 — field was left blank by the vendor's billing system
        {"line_number": 2, "description": "Razor Clams (500g, fresh)", "quantity": 120, "unit_price": 0, "total": 0},
    ],
    "total_amount": 2520.00,
})


# ═══════════════════════════════════════════════════════════════════
#  SCENARIO 14: MISSING QUANTITY ON INVOICE
#  PO-014 (CSV) → INV-14001 (CSV)
#  One invoice line item has quantity = 0.
#  Expected: mismatch — missing_field (quantity)
# ═══════════════════════════════════════════════════════════════════

print("Scenario 14: Missing quantity on invoice line (CSV -> CSV)")

make_csv(
    OUT_PO / "PO-014.csv",
    header_meta={"po_number": "PO-014", "vendor_name": "Coral Reef Exports Pte Ltd", "date": "2025-04-02", "currency": "USD"},
    columns=["line_number", "description", "quantity", "unit_price", "total"],
    rows=[
        [1, "Red Snapper Fillets (1kg, skinless)", 80, 26.00, 2080.00],
        [2, "Barramundi Whole (800g–1.2kg, fresh)", 50, 19.50, 975.00],
    ],
)

make_csv(
    OUT_INV / "INV-14001.csv",
    header_meta={"invoice_number": "INV-14001", "po_number": "PO-014", "vendor_name": "Coral Reef Exports Pte Ltd", "date": "2025-04-16", "currency": "USD"},
    columns=["line_number", "description", "quantity", "unit_price", "total"],
    rows=[
        [1, "Red Snapper Fillets (1kg, skinless)", 80, 26.00, 2080.00],
        # quantity is 0 — omitted from invoice submission
        [2, "Barramundi Whole (800g–1.2kg, fresh)", 0, 19.50, 0],
    ],
)


# ═══════════════════════════════════════════════════════════════════
#  SCENARIO 15: MISSING ITEM DESCRIPTION ON INVOICE
#  PO-015 (JSON) → INV-15001 (JSON)
#  One invoice line item has an empty description field.
#  Expected: mismatch — missing_field (description)
# ═══════════════════════════════════════════════════════════════════

print("Scenario 15: Missing item description on invoice line (JSON -> JSON)")

make_json(OUT_PO / "PO-015.json", {
    "po_number": "PO-015", "vendor_name": "Arctic Waters AS", "date": "2025-04-03", "currency": "USD",
    "line_items": [
        {"line_number": 1, "description": "Greenland Halibut Steaks (200g, frozen)", "quantity": 200, "unit_price": 18.75, "total": 3750.00},
        {"line_number": 2, "description": "Arctic Char Fillets (500g, vacuum-packed)", "quantity": 100, "unit_price": 24.00, "total": 2400.00},
    ],
    "total_amount": 6150.00,
})

make_json(OUT_INV / "INV-15001.json", {
    "invoice_number": "INV-15001", "po_number": "PO-015", "vendor_name": "Arctic Waters AS",
    "date": "2025-04-17", "currency": "USD",
    "line_items": [
        {"line_number": 1, "description": "Greenland Halibut Steaks (200g, frozen)", "quantity": 200, "unit_price": 18.75, "total": 3750.00},
        # description is blank — vendor's ERP system exported a blank product name
        {"line_number": 2, "description": "", "quantity": 100, "unit_price": 24.00, "total": 2400.00},
    ],
    "total_amount": 6150.00,
})


# ═══════════════════════════════════════════════════════════════════
#  SCENARIO 16: MISSING DATE ON INVOICE
#  PO-016 (CSV) → INV-16001 (CSV)
#  The invoice CSV has no date field in its metadata block.
#  Expected: mismatch — missing_field (date), invoice excluded from comparison
# ═══════════════════════════════════════════════════════════════════

print("Scenario 16: Missing date on invoice (CSV -> CSV, no date field)")

make_csv(
    OUT_PO / "PO-016.csv",
    header_meta={"po_number": "PO-016", "vendor_name": "Southern Seas Trading Co.", "date": "2025-04-04", "currency": "USD"},
    columns=["line_number", "description", "quantity", "unit_price", "total"],
    rows=[
        [1, "Mahi-Mahi Loins (1kg, skinless, IQF)", 150, 22.00, 3300.00],
        [2, "Swordfish Steaks (200g, fresh)", 80, 31.50, 2520.00],
    ],
)

# No date field in header_meta — invoice CSV has no date
make_csv(
    OUT_INV / "INV-16001.csv",
    header_meta={"invoice_number": "INV-16001", "po_number": "PO-016", "vendor_name": "Southern Seas Trading Co.", "currency": "USD"},
    columns=["line_number", "description", "quantity", "unit_price", "total"],
    rows=[
        [1, "Mahi-Mahi Loins (1kg, skinless, IQF)", 150, 22.00, 3300.00],
        [2, "Swordfish Steaks (200g, fresh)", 80, 31.50, 2520.00],
    ],
)


# ═══════════════════════════════════════════════════════════════════
#  SCENARIO 17: MISSING PO NUMBER ON INVOICE
#  INV-17001 has no po_number field — cannot be matched to any PO.
#  Expected: flagged as orphan with "no PO number specified" message
# ═══════════════════════════════════════════════════════════════════

print("Scenario 17: Missing PO number on invoice (CSV, po_number blank)")

# No PO file for this one — the invoice itself is the anomaly
make_csv(
    OUT_INV / "INV-17001.csv",
    header_meta={"invoice_number": "INV-17001", "po_number": "", "vendor_name": "Unnamed Fisheries Co.", "date": "2025-04-20", "currency": "USD"},
    columns=["line_number", "description", "quantity", "unit_price", "total"],
    rows=[[1, "Assorted Fresh Fish (1kg, market price)", 40, 15.00, 600.00]],
)


# ═══════════════════════════════════════════════════════════════════
#  SCENARIO 18: MISSING INVOICE NUMBER
#  INV-18001.csv has no invoice_number field in its metadata.
#  Expected: flagged as extraction error, skipped entirely — not written to DB
# ═══════════════════════════════════════════════════════════════════

print("Scenario 18: Missing invoice number (CSV, no invoice_number field)")

make_csv(
    OUT_INV / "INV-18001.csv",
    # invoice_number key is intentionally absent from header_meta
    header_meta={"po_number": "PO-013", "vendor_name": "Deep Blue Seafoods Ltd", "date": "2025-04-14", "currency": "USD"},
    columns=["line_number", "description", "quantity", "unit_price", "total"],
    rows=[[1, "Dungeness Crab Whole (1.5kg, live-weight)", 60, 42.00, 2520.00]],
)


# ═══════════════════════════════════════════════════════════════════
#  SCENARIO 19: MISSING PO NUMBER ON PO
#  PO-bad.csv has no po_number field in its metadata.
#  Expected: flagged as extraction error, skipped entirely — not written to DB
# ═══════════════════════════════════════════════════════════════════

print("Scenario 19: Missing PO number on PO (CSV, no po_number field)")

make_csv(
    OUT_PO / "PO-bad.csv",
    # po_number key is intentionally absent from header_meta
    header_meta={"vendor_name": "Mystery Vendor Ltd", "date": "2025-04-05", "currency": "USD"},
    columns=["line_number", "description", "quantity", "unit_price", "total"],
    rows=[[1, "Unknown Product", 10, 50.00, 500.00]],
)


# ═══════════════════════════════════════════════════════════════════
#  SUMMARY
# ═══════════════════════════════════════════════════════════════════

print("\n" + "=" * 60)
print("FILES GENERATED:")
print("=" * 60)
print("\nPurchase Orders:")
for f in sorted(OUT_PO.iterdir()):
    print(f"  {f.name:30s} ({f.suffix})")
print("\nInvoices:")
for f in sorted(OUT_INV.iterdir()):
    print(f"  {f.name:30s} ({f.suffix})")
print(f"\nTotal: {len(list(OUT_PO.iterdir()))} POs, {len(list(OUT_INV.iterdir()))} Invoices")
print("\nSCENARIO MAP:")
print("-" * 60)
print("PO-001 (CSV)  -> INV-1001,1002,1003 (CSV)        : Perfect match [dirty dates/whitespace]")
print("PO-002 (PDF)  -> INV-2001 (JSON, PRICE X)         : Price mismatch [dirty: no currency, double space]")
print("              -> INV-2002 (JSON, OK)")
print("PO-003 (JSON) -> INV-3001 (PNG, QTY X)            : Quantity mismatch [dirty: vendor all-caps]")
print("              -> INV-3002 (PNG, OK)")
print("PO-004 (CSV)  -> INV-4001,4002 (PDF)              : Missing invoice line [dirty: notes in header]")
print("PO-005 (PNG)  -> INV-5001 (CSV, TITLE X)          : Description mismatch [dirty: price formatting]")
print("PO-006 (JSON) -> INV-6001 (CSV, EXTRA ITEM)       : Extra item on invoice / overbilling")
print("PO-007 (CSV)  -> INV-7001 (JSON, VENDOR X)        : Vendor name mismatch (Ltd vs LLC)")
print("PO-008 (PDF)  -> INV-8001 (PDF, DATE BEFORE PO)   : Invoice predates PO — date continuity error")
print("PO-009 (CSV)  -> INV-9001 (CSV, EUR vs USD)        : Currency mismatch")
print("PO-010 (JSON) -> INV-10001 (JSON, ROUNDING X)     : Rounding discrepancy on line total")
print("PO-011 (CSV)  -> INV-11001.csv + INV-11001-dup    : Duplicate invoice in folder (dedup test)")
print("PO-012 (JSON) -> INV-12001 (JSON, REORDERED)      : Items in different order — full match expected")
print("(none)        -> INV-9901 (CSV, PO-999 missing)   : Orphan invoice — non-existent PO reference")
print("PO-013 (JSON) -> INV-13001 (JSON, PRICE=0)        : Missing unit price on invoice line")
print("PO-014 (CSV)  -> INV-14001 (CSV, QTY=0)           : Missing quantity on invoice line")
print("PO-015 (JSON) -> INV-15001 (JSON, DESC='')        : Missing item description on invoice line")
print("PO-016 (CSV)  -> INV-16001 (CSV, no date)         : Missing date on invoice — excluded from comparison")
print("(none)        -> INV-17001 (CSV, po_number='')    : Orphan invoice — no PO number specified")
print("(none)        -> INV-18001 (CSV, no invoice_num) : Extraction error — skipped, not written to DB")
print("PO-bad (CSV)  -> (none)                          : Extraction error — skipped, not written to DB")
