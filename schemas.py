"""
Shared Data Schemas
===================
Pydantic models that define the normalized format for POs, Invoices,
and Match Results. These are the contracts between agents — both agents
agree on these shapes.

Used by:
    - Preprocessing agent (writes POs and Invoices in this format)
    - Discrepancy agent (reads POs and Invoices, writes MatchResults)
    - Supabase tables mirror these schemas
"""

from typing import Optional
from pydantic import BaseModel, Field
from enum import Enum


# ═══════════════════════════════════════════════════════════════════
#  LINE ITEMS — the atomic unit both POs and Invoices share
# ═══════════════════════════════════════════════════════════════════

class LineItem(BaseModel):
    """A single line on a PO or Invoice."""
    line_number: int = Field(description="Position on the document (1-indexed)")
    description: str = Field(description="Item description as written on the document")
    quantity: float = Field(description="Number of units")
    unit_price: float = Field(description="Price per unit")
    total: float = Field(description="Line total (quantity × unit_price)")


# ═══════════════════════════════════════════════════════════════════
#  PURCHASE ORDER — normalized from any input format
# ═══════════════════════════════════════════════════════════════════

class PurchaseOrder(BaseModel):
    """Normalized PO record. Written to the purchase_orders table."""
    po_number: str = Field(description="Unique PO identifier")
    vendor_name: str = Field(description="Supplier / vendor name")
    date: str = Field(description="PO date (YYYY-MM-DD)")
    line_items: list[LineItem] = Field(description="All line items on the PO")
    total_amount: float = Field(description="Grand total of the PO")
    currency: Optional[str] = Field(default=None, description="Currency code (None if not specified on the document)")
    source_file: str = Field(description="Original filename this was extracted from")
    notes: str = Field(default="", description="Any additional notes or terms")


# ═══════════════════════════════════════════════════════════════════
#  INVOICE — normalized from Xero / manual upload
# ═══════════════════════════════════════════════════════════════════

class Invoice(BaseModel):
    """Normalized Invoice record. Written to the invoices table."""
    invoice_number: str = Field(description="Unique invoice identifier")
    po_number: str = Field(description="PO number this invoice references")
    vendor_name: str = Field(description="Supplier / vendor name")
    date: str = Field(description="Invoice date (YYYY-MM-DD)")
    line_items: list[LineItem] = Field(description="All line items on the invoice")
    total_amount: float = Field(description="Grand total of the invoice")
    currency: Optional[str] = Field(default=None, description="Currency code (None if not specified on the document)")
    source_file: str = Field(description="Original filename this was extracted from")
    notes: str = Field(default="", description="Any additional notes or payment terms")


# ═══════════════════════════════════════════════════════════════════
#  MATCH RESULTS — output of the discrepancy checker
# ═══════════════════════════════════════════════════════════════════

class DiscrepancyType(str, Enum):
    PRICE_MISMATCH = "price_mismatch"
    QUANTITY_MISMATCH = "quantity_mismatch"
    TITLE_MISMATCH = "title_mismatch"
    MISSING_ON_INVOICE = "missing_on_invoice"
    EXTRA_ON_INVOICE = "extra_on_invoice"
    TOTAL_MISMATCH = "total_mismatch"
    VENDOR_MISMATCH = "vendor_mismatch"
    CURRENCY_MISMATCH = "currency_mismatch"
    DATE_CONTINUITY_ERROR = "date_continuity_error"
    ROUNDING_ERROR = "rounding_error"
    MISSING_FIELD = "missing_field"


class LineDiscrepancy(BaseModel):
    """A single discrepancy found between a PO line and an Invoice line."""
    discrepancy_type: DiscrepancyType
    field: str = Field(description="Which field differs (description, quantity, unit_price, total)")
    po_value: str = Field(description="Value from the PO")
    invoice_value: str = Field(description="Value from the Invoice")
    explanation: str = Field(description="Human-readable explanation of the discrepancy")


class MatchStatus(str, Enum):
    FULL_MATCH = "full_match"
    PARTIAL_MATCH = "partial_match"
    MISMATCH = "mismatch"
    UNMATCHED = "unmatched"  # PO has no corresponding invoice


class MatchResult(BaseModel):
    """Result of comparing one PO against its corresponding Invoice."""
    po_number: str
    invoice_number: str | None = Field(default=None, description="None if unmatched")
    status: MatchStatus
    discrepancies: list[LineDiscrepancy] = Field(default_factory=list)
    summary: str = Field(description="One-line summary of the match result")
    checked_at: str = Field(description="ISO timestamp of when the check was run")
