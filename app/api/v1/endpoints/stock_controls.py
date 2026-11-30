import uuid
from typing import List, Optional
from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.core.database import get_db
from app.api.dependencies import get_current_user, require_permission
from app.models.auth import User
from app.schemas.stock_control import (
    SaleEventCreate,
    SaleEventOut,
    ManualIssueCreate,
    ManualIssueOut,
    StockReturnLossCreate,
    StockReturnLossOut,
    AuditSessionCreate,
    AuditCountEntry,
    AuditSessionOut,
    ProductAvailabilityOut,
    ExpiryAlertOut
)
from app.services.sale_service import process_sale_event, create_manual_issue, post_manual_issue
from app.services.return_service import create_return_loss_draft, post_return_loss
from app.services.audit_service import create_audit_session, record_audit_counts, post_audit_adjustments
from app.services.expiry_service import get_product_availability, get_expiry_alerts

router = APIRouter(prefix="/stock-controls", tags=["Stock Controls (Gate D: Modules 12-15)"])

# ─── Module 12: Sales & Stock Out ────────────────────────────────────────────

@router.post("/sales/events", response_model=SaleEventOut, status_code=status.HTTP_201_CREATED)
async def handle_sale_event(
    data: SaleEventCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """
    Module 12: Connect external billing / CRM sales.
    - If is_paid=False: saved as PENDING, zero stock effect.
    - If is_paid=True: deducts stock atomically once.
    - Retries with the same bill_id+line_id do not duplicate deductions.
    """
    return await process_sale_event(db, data, current_user.id)

@router.post("/manual-issues", response_model=ManualIssueOut, status_code=201)
async def draft_manual_issue(
    data: ManualIssueCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission("stock_adjustments", "create"))
):
    """Create draft manual stock issue (sampling, internal use, R&D)."""
    return await create_manual_issue(db, data, current_user.id)

@router.post("/manual-issues/{issue_id}/post", response_model=ManualIssueOut)
async def approve_and_post_issue(
    issue_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    manager: User = Depends(require_permission("stock_adjustments", "approve"))
):
    """Manager approves and posts manual issue; deducts from ledger."""
    return await post_manual_issue(db, issue_id, manager.id)

# ─── Module 13: Returns, Damage & Write-offs ─────────────────────────────────

@router.post("/returns-losses", response_model=StockReturnLossOut, status_code=201)
async def draft_return_or_loss(
    data: StockReturnLossCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission("stock_adjustments", "create"))
):
    """
    Draft customer returns, supplier returns, write-offs, or condition transfers.
    Zero stock movement occurs until posted.
    """
    return await create_return_loss_draft(db, data, current_user.id)

@router.post("/returns-losses/{document_id}/post", response_model=StockReturnLossOut)
async def post_return_or_loss_document(
    document_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    manager: User = Depends(require_permission("stock_adjustments", "approve"))
):
    """
    Manager posts return, write-off, or condition transfer:
    - CUSTOMER_RETURN: adds accepted packs (+)
    - SUPPLIER_RETURN: subtracts dispatched packs (-)
    - WRITE_OFF: subtracts damaged packs (-)
    - CONDITION_TRANSFER: paired bucket transfer (0 net change)
    """
    return await post_return_loss(db, document_id, manager.id)

# ─── Module 14: Physical Stock Audit & Adjustments ───────────────────────────

@router.post("/audits", response_model=AuditSessionOut, status_code=201)
async def create_new_audit_session(
    data: AuditSessionCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission("stock_adjustments", "create"))
):
    """Capture snapshot of current ledger balances for a count session."""
    return await create_audit_session(db, data, current_user.id)

@router.post("/audits/{session_id}/counts", response_model=AuditSessionOut)
async def submit_audit_counts(
    session_id: uuid.UUID,
    counts: List[AuditCountEntry],
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Record blind physical counts; calculates variance = counted - snapshot."""
    return await record_audit_counts(db, session_id, counts)

@router.post("/audits/{session_id}/post", response_model=AuditSessionOut)
async def post_audit_variance_adjustments(
    session_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    manager: User = Depends(require_permission("stock_adjustments", "approve"))
):
    """
    Approve and post audit adjustment.
    Posts ONLY the delta variance (+ or -) through the ledger.
    Never overwrites balance directly!
    """
    return await post_audit_adjustments(db, session_id, manager.id)

# ─── Module 15: Batch Availability, Expiry & Alerts ──────────────────────────

@router.get("/availability/{product_id}", response_model=ProductAvailabilityOut)
async def inspect_product_availability(
    product_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """
    View total physical stock vs saleable available stock.
    Expired and quarantined stock is blocked from saleable count but retained on-hand.
    """
    return await get_product_availability(db, product_id)

@router.get("/availability/alerts/expiry", response_model=List[ExpiryAlertOut])
async def list_expiry_alerts(
    window_days: int = Query(90, ge=1, le=365),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """List batches expiring within window_days (CRITICAL <30d, WARNING <60d, NOTICE <90d)."""
    return await get_expiry_alerts(db, window_days)
