import uuid
from typing import Optional
from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.api.dependencies import get_current_user, require_permission
from app.models.auth import User
from app.schemas.reports import (
    PurchaseReportResponse,
    SupplierReportResponse,
    StockValuationReportResponse,
    ReconciliationReportResponse,
    DashboardResponse
)
from app.services.report_service import (
    generate_purchase_report,
    generate_supplier_report,
    generate_stock_valuation_report,
    generate_movement_reconciliation_report,
    generate_dashboard_kpis
)

router = APIRouter(prefix="/reports", tags=["Reports & Dashboard (Gate F: Modules 17-19)"])

@router.get("/purchases", response_model=PurchaseReportResponse)
async def get_purchase_orders_report(
    supplier_id: Optional[uuid.UUID] = Query(None),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """
    Module 17: Purchase Order summary report.
    Tracks ordered, received, pending quantities and before-tax pending goods value.
    """
    return await generate_purchase_report(db, supplier_id=supplier_id)

@router.get("/suppliers", response_model=SupplierReportResponse)
async def get_suppliers_summary_report(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """
    Module 17: Supplier workspace report.
    Separates undelivered goods value from full supplier metrics.
    """
    return await generate_supplier_report(db)

@router.get("/valuation", response_model=StockValuationReportResponse)
async def get_inventory_valuation_report(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """
    Module 18: Stock valuation report using actual cost layers.
    Distinguishes physical on-hand from saleable available and blocked quantities.
    """
    return await generate_stock_valuation_report(db)

@router.get("/reconciliation", response_model=ReconciliationReportResponse)
async def get_stock_movement_reconciliation(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """
    Module 18: Authoritative Movement Reconciliation.
    Formula: Opening + Receipts + Customer Returns - Sales - Write-offs + Adjustments = Closing Physical.
    Pending audit variances are explicitly tracked and excluded until approved.
    """
    return await generate_movement_reconciliation_report(db)

@router.get("/dashboard", response_model=DashboardResponse)
async def get_inventory_dashboard(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """
    Module 19: Actionable Inventory Dashboard.
    Surfaces consistent summary KPIs and active work queues (Low Stock, Expiry Risk, Overdue POs).
    """
    return await generate_dashboard_kpis(db)
