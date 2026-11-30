import uuid
from decimal import Decimal
from typing import Optional, List, Dict, Any
from datetime import datetime, date
from pydantic import BaseModel, ConfigDict, Field

# ─── Module 17: Purchase & Supplier Reports ──────────────────────────────────

class POLineReportItem(BaseModel):
    product_id: uuid.UUID
    product_name: str
    sku: str
    ordered_quantity: Decimal
    received_quantity: Decimal
    pending_quantity: Decimal
    unit_purchase_price: Decimal
    pending_goods_value: Decimal

class POReportItem(BaseModel):
    po_id: uuid.UUID
    po_number: str
    supplier_id: uuid.UUID
    supplier_name: str
    status: str
    ordered_date: Optional[str] = None
    expected_delivery_date: Optional[str] = None
    total_ordered_quantity: Decimal
    total_received_quantity: Decimal
    total_pending_quantity: Decimal
    total_ordered_amount: Decimal
    total_received_amount: Decimal
    total_pending_amount: Decimal
    lines: List[POLineReportItem] = []

class PurchaseReportResponse(BaseModel):
    total_pos_count: int
    grand_ordered_quantity: Decimal
    grand_received_quantity: Decimal
    grand_pending_quantity: Decimal
    grand_pending_goods_value: Decimal
    items: List[POReportItem] = []

class SupplierReportItem(BaseModel):
    supplier_id: uuid.UUID
    supplier_code: str
    supplier_name: str
    is_blacklisted: bool
    total_pos_issued: int
    open_pos_count: int
    total_ordered_value: Decimal
    total_received_value: Decimal
    pending_delivery_value: Decimal

class SupplierReportResponse(BaseModel):
    total_suppliers: int
    grand_pending_delivery_value: Decimal
    items: List[SupplierReportItem] = []

# ─── Module 18: Inventory Reports & Valuation ────────────────────────────────

class StockValuationItem(BaseModel):
    product_id: uuid.UUID
    sku: str
    product_name: str
    category_name: str
    physical_on_hand: Decimal
    blocked_quantity: Decimal # Quarantined, damaged, expired
    saleable_available: Decimal
    weighted_unit_cost: Decimal
    physical_stock_value: Decimal
    saleable_stock_value: Decimal
    cost_completeness: str # "VERIFIED", "PARTIAL", "UNVERIFIED"

class StockValuationReportResponse(BaseModel):
    as_of_time: datetime
    total_products_tracked: int
    total_physical_units: Decimal
    total_saleable_units: Decimal
    total_blocked_units: Decimal
    total_physical_valuation: Decimal
    total_saleable_valuation: Decimal
    items: List[StockValuationItem] = []

class MovementReconciliationSummary(BaseModel):
    product_id: uuid.UUID
    sku: str
    product_name: str
    opening_units: Decimal
    receipt_units: Decimal
    customer_return_units: Decimal
    paid_sale_units: Decimal
    supplier_return_units: Decimal
    write_off_units: Decimal
    adjustment_units: Decimal
    closing_physical_units: Decimal
    pending_audit_variance: Decimal # Excluded from physical stock until posted!

class ReconciliationReportResponse(BaseModel):
    timezone: str = "Asia/Kolkata"
    as_of_time: datetime
    grand_opening: Decimal
    grand_receipts: Decimal
    grand_customer_returns: Decimal
    grand_sales: Decimal
    grand_write_offs: Decimal
    grand_closing_physical: Decimal
    items: List[MovementReconciliationSummary] = []

# ─── Module 19: Dashboard & Work Queues ──────────────────────────────────────

class DashboardSummaryCards(BaseModel):
    physical_on_hand_units: Decimal
    saleable_available_units: Decimal
    receipt_units_total: Decimal
    paid_sale_units_total: Decimal
    write_off_units_total: Decimal
    total_valuation_inr: Decimal
    categories_count: int
    active_products_count: int

class DashboardWorkQueueItem(BaseModel):
    queue_name: str # "LOW_STOCK", "EXPIRY_RISK", "PENDING_APPROVAL", "OVERDUE_PO", "BARCODE_CONFLICT"
    severity: str   # "CRITICAL", "WARNING", "INFO"
    count: int
    description: str

class DashboardResponse(BaseModel):
    business_date: str
    timezone: str = "Asia/Kolkata"
    last_refresh: datetime
    summary: DashboardSummaryCards
    work_queues: List[DashboardWorkQueueItem] = []
