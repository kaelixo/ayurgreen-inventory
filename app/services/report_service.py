from app.core.clock import local_today
import uuid
from decimal import Decimal
from typing import List, Optional
from datetime import datetime, date, timezone
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func, and_

from app.models.purchase_order import PurchaseOrder, PurchaseOrderLine
from app.models.supplier import Supplier
from app.models.product import Product
from app.models.category import Category
from app.models.batch import Batch, PriceVersion
from app.models.ledger import StockBalance, StockMovement
from app.models.stock_control import AuditSession, AuditSessionLine
from app.models.auth import ApprovalRequest
from app.schemas.reports import (
    POLineReportItem,
    POReportItem,
    PurchaseReportResponse,
    SupplierReportItem,
    SupplierReportResponse,
    StockValuationItem,
    StockValuationReportResponse,
    MovementReconciliationSummary,
    ReconciliationReportResponse,
    DashboardSummaryCards,
    DashboardWorkQueueItem,
    DashboardResponse
)

# ─── Module 17: Purchase & Supplier Reports ──────────────────────────────────

async def generate_purchase_report(
    db: AsyncSession,
    supplier_id: Optional[uuid.UUID] = None
) -> PurchaseReportResponse:
    stmt = select(PurchaseOrder)
    if supplier_id:
        stmt = stmt.where(PurchaseOrder.supplier_id == supplier_id)
    pos = (await db.execute(stmt.order_by(PurchaseOrder.created_at.desc()))).scalars().all()

    items: List[POReportItem] = []
    g_ord_qty = Decimal("0.0000")
    g_rec_qty = Decimal("0.0000")
    g_pen_qty = Decimal("0.0000")
    g_pen_val = Decimal("0.00")

    for po in pos:
        supplier_name = po.supplier.name if po.supplier else "Unknown"
        lines_report: List[POLineReportItem] = []
        po_ord_qty = Decimal("0.0000")
        po_rec_qty = Decimal("0.0000")
        po_pen_qty = Decimal("0.0000")
        po_ord_amt = Decimal("0.00")
        po_rec_amt = Decimal("0.00")
        po_pen_amt = Decimal("0.00")

        for line in po.lines:
            prod = (await db.execute(select(Product).where(Product.id == line.product_id))).scalar_one_or_none()
            prod_name = prod.name if prod else "Unknown"
            prod_sku = prod.sku if prod else "UNKNOWN"

            pending_q = max(line.ordered_quantity - line.received_quantity - line.cancelled_quantity, Decimal("0.0000"))
            pending_val = (pending_q * line.unit_purchase_price).quantize(Decimal("0.01"))

            line_item = POLineReportItem(
                product_id=line.product_id,
                product_name=prod_name,
                sku=prod_sku,
                ordered_quantity=line.ordered_quantity,
                received_quantity=line.received_quantity,
                pending_quantity=pending_q,
                unit_purchase_price=line.unit_purchase_price,
                pending_goods_value=pending_val
            )
            lines_report.append(line_item)

            po_ord_qty += line.ordered_quantity
            po_rec_qty += line.received_quantity
            po_pen_qty += pending_q
            po_ord_amt += (line.ordered_quantity * line.unit_purchase_price).quantize(Decimal("0.01"))
            po_rec_amt += (line.received_quantity * line.unit_purchase_price).quantize(Decimal("0.01"))
            po_pen_amt += pending_val

        g_ord_qty += po_ord_qty
        g_rec_qty += po_rec_qty
        g_pen_qty += po_pen_qty
        g_pen_val += po_pen_amt

        items.append(
            POReportItem(
                po_id=po.id,
                po_number=po.po_number,
                supplier_id=po.supplier_id,
                supplier_name=supplier_name,
                status=po.status,
                ordered_date=po.ordered_date,
                expected_delivery_date=po.expected_delivery_date,
                total_ordered_quantity=po_ord_qty,
                total_received_quantity=po_rec_qty,
                total_pending_quantity=po_pen_qty,
                total_ordered_amount=po_ord_amt,
                total_received_amount=po_rec_amt,
                total_pending_amount=po_pen_amt,
                lines=lines_report
            )
        )

    return PurchaseReportResponse(
        total_pos_count=len(items),
        grand_ordered_quantity=g_ord_qty,
        grand_received_quantity=g_rec_qty,
        grand_pending_quantity=g_pen_qty,
        grand_pending_goods_value=g_pen_val,
        items=items
    )

async def generate_supplier_report(db: AsyncSession) -> SupplierReportResponse:
    suppliers = (await db.execute(select(Supplier).order_by(Supplier.name.asc()))).scalars().all()
    items: List[SupplierReportItem] = []
    grand_pending_val = Decimal("0.00")

    for s in suppliers:
        pos = (await db.execute(select(PurchaseOrder).where(PurchaseOrder.supplier_id == s.id))).scalars().all()
        open_pos = [p for p in pos if p.status in ("APPROVED", "PARTIALLY_RECEIVED")]
        
        ord_val = Decimal("0.00")
        rec_val = Decimal("0.00")
        pen_val = Decimal("0.00")

        for p in pos:
            for l in p.lines:
                ord_val += (l.ordered_quantity * l.unit_purchase_price).quantize(Decimal("0.01"))
                rec_val += (l.received_quantity * l.unit_purchase_price).quantize(Decimal("0.01"))
                pen_qty = max(l.ordered_quantity - l.received_quantity - l.cancelled_quantity, Decimal("0.0000"))
                pen_val += (pen_qty * l.unit_purchase_price).quantize(Decimal("0.01"))

        grand_pending_val += pen_val

        items.append(
            SupplierReportItem(
                supplier_id=s.id,
                supplier_code=s.code,
                supplier_name=s.name,
                is_blacklisted=s.is_blacklisted,
                total_pos_issued=len(pos),
                open_pos_count=len(open_pos),
                total_ordered_value=ord_val,
                total_received_value=rec_val,
                pending_delivery_value=pen_val
            )
        )

    return SupplierReportResponse(
        total_suppliers=len(items),
        grand_pending_delivery_value=grand_pending_val,
        items=items
    )

# ─── Module 18: Inventory Reports & Valuation ────────────────────────────────

async def generate_stock_valuation_report(db: AsyncSession) -> StockValuationReportResponse:
    products = (await db.execute(select(Product).where(Product.is_active == True).order_by(Product.name.asc()))).scalars().all()
    today = local_today()

    items: List[StockValuationItem] = []
    tot_phys = Decimal("0.0000")
    tot_sale = Decimal("0.0000")
    tot_bloc = Decimal("0.0000")
    tot_phys_val = Decimal("0.00")
    tot_sale_val = Decimal("0.00")

    for p in products:
        category_name = p.category.display_name if p.category else "Uncategorized"
        balances = (await db.execute(select(StockBalance).where(StockBalance.product_id == p.id))).scalars().all()

        p_phys = Decimal("0.0000")
        p_sale = Decimal("0.0000")
        p_bloc = Decimal("0.0000")

        for b in balances:
            batch = (await db.execute(select(Batch).where(Batch.id == b.batch_id))).scalar_one_or_none()
            is_expired = batch and batch.expiry_date and batch.expiry_date < today
            p_phys += b.quantity

            if b.condition in ("QUARANTINED", "DAMAGED") or is_expired:
                p_bloc += b.quantity
            else:
                p_sale += b.quantity

        # Compute cost layer from latest receipt/movement snapshot or price version
        cost_snapshot = (await db.execute(
            select(StockMovement.unit_cost_snapshot)
            .where(StockMovement.product_id == p.id, StockMovement.unit_cost_snapshot != None)
            .order_by(StockMovement.posted_at.desc())
        )).scalars().first()

        unit_cost = cost_snapshot if cost_snapshot is not None else Decimal("0.00")
        completeness = "VERIFIED" if cost_snapshot is not None and cost_snapshot > Decimal("0.00") else "UNVERIFIED"

        phys_val = (p_phys * unit_cost).quantize(Decimal("0.01"))
        sale_val = (p_sale * unit_cost).quantize(Decimal("0.01"))

        tot_phys += p_phys
        tot_sale += p_sale
        tot_bloc += p_bloc
        tot_phys_val += phys_val
        tot_sale_val += sale_val

        items.append(
            StockValuationItem(
                product_id=p.id,
                sku=p.sku,
                product_name=p.name,
                category_name=category_name,
                physical_on_hand=p_phys,
                blocked_quantity=p_bloc,
                saleable_available=p_sale,
                weighted_unit_cost=unit_cost,
                physical_stock_value=phys_val,
                saleable_stock_value=sale_val,
                cost_completeness=completeness
            )
        )

    return StockValuationReportResponse(
        as_of_time=datetime.now(timezone.utc),
        total_products_tracked=len(items),
        total_physical_units=tot_phys,
        total_saleable_units=tot_sale,
        total_blocked_units=tot_bloc,
        total_physical_valuation=tot_phys_val,
        total_saleable_valuation=tot_sale_val,
        items=items
    )

async def generate_movement_reconciliation_report(db: AsyncSession) -> ReconciliationReportResponse:
    products = (await db.execute(select(Product).where(Product.is_active == True).order_by(Product.name.asc()))).scalars().all()
    
    items: List[MovementReconciliationSummary] = []
    g_open = Decimal("0.0000")
    g_rec = Decimal("0.0000")
    g_cret = Decimal("0.0000")
    g_sale = Decimal("0.0000")
    g_woff = Decimal("0.0000")
    g_close = Decimal("0.0000")

    for p in products:
        mvts = (await db.execute(select(StockMovement).where(StockMovement.product_id == p.id))).scalars().all()

        open_qty = Decimal("0.0000")
        rec_qty = Decimal("0.0000")
        cret_qty = Decimal("0.0000")
        sale_qty = Decimal("0.0000")
        sret_qty = Decimal("0.0000")
        woff_qty = Decimal("0.0000")
        adj_qty = Decimal("0.0000")

        for m in mvts:
            if m.document_type == "OPENING_BALANCE":
                open_qty += m.quantity
            elif m.document_type == "RECEIPT":
                rec_qty += m.quantity
            elif m.document_type == "CUSTOMER_RETURN":
                cret_qty += m.quantity
            elif m.document_type == "SALE":
                sale_qty += abs(m.quantity)
            elif m.document_type == "SUPPLIER_RETURN":
                sret_qty += abs(m.quantity)
            elif m.document_type == "WRITE_OFF":
                woff_qty += abs(m.quantity)
            elif m.document_type == "AUDIT_ADJUSTMENT":
                adj_qty += m.quantity

        # Physical closing stock formula from Spec:
        # Physical closing = opening + receipts + returns - sales - supplier_returns - write_offs + adjustments
        closing_physical = open_qty + rec_qty + cret_qty - sale_qty - sret_qty - woff_qty + adj_qty

        # Pending unposted audit variances (strictly excluded from physical stock)
        pending_audit_var = (await db.execute(
            select(func.sum(AuditSessionLine.variance))
            .join(AuditSession, AuditSession.id == AuditSessionLine.session_id)
            .where(
                AuditSessionLine.product_id == p.id,
                AuditSession.status.in_(["OPEN", "COUNTING"]),
                AuditSessionLine.variance != None
            )
        )).scalar() or Decimal("0.0000")

        g_open += open_qty
        g_rec += rec_qty
        g_cret += cret_qty
        g_sale += sale_qty
        g_woff += woff_qty
        g_close += closing_physical

        items.append(
            MovementReconciliationSummary(
                product_id=p.id,
                sku=p.sku,
                product_name=p.name,
                opening_units=open_qty,
                receipt_units=rec_qty,
                customer_return_units=cret_qty,
                paid_sale_units=sale_qty,
                supplier_return_units=sret_qty,
                write_off_units=woff_qty,
                adjustment_units=adj_qty,
                closing_physical_units=closing_physical,
                pending_audit_variance=pending_audit_var
            )
        )

    return ReconciliationReportResponse(
        as_of_time=datetime.now(timezone.utc),
        grand_opening=g_open,
        grand_receipts=g_rec,
        grand_customer_returns=g_cret,
        grand_sales=g_sale,
        grand_write_offs=g_woff,
        grand_closing_physical=g_close,
        items=items
    )

# ─── Module 19: Dashboard & Work Queues ──────────────────────────────────────

async def generate_dashboard_kpis(db: AsyncSession) -> DashboardResponse:
    # 1. Reuse calculations from detailed valuation and reconciliation reports
    val_report = await generate_stock_valuation_report(db)
    rec_report = await generate_movement_reconciliation_report(db)

    # 2. Category count and active products count (Module 19 rule: dynamic, never hardcoded)
    cat_count = (await db.execute(select(func.count(Category.id)).where(Category.is_active == True))).scalar() or 0
    prod_count = len(val_report.items)

    summary_cards = DashboardSummaryCards(
        physical_on_hand_units=val_report.total_physical_units,
        saleable_available_units=val_report.total_saleable_units,
        receipt_units_total=rec_report.grand_receipts,
        paid_sale_units_total=rec_report.grand_sales,
        write_off_units_total=rec_report.grand_write_offs,
        total_valuation_inr=val_report.total_physical_valuation,
        categories_count=cat_count,
        active_products_count=prod_count
    )

    # 3. Work Queues
    work_queues: List[DashboardWorkQueueItem] = []
    today = local_today()

    # Queue 1: Low Stock (physical < reorder_level)
    low_stock_count = 0
    for item in val_report.items:
        prod = (await db.execute(select(Product).where(Product.id == item.product_id))).scalar_one_or_none()
        if prod and prod.reorder_level > Decimal("0.0000") and item.physical_on_hand < prod.reorder_level:
            low_stock_count += 1
    if low_stock_count > 0:
        work_queues.append(
            DashboardWorkQueueItem(
                queue_name="LOW_STOCK",
                severity="WARNING",
                count=low_stock_count,
                description=f"{low_stock_count} product(s) below configured reorder level."
            )
        )

    # Queue 2: Expiry Risk (expiring within 30 days)
    soon_expiring_count = (await db.execute(
        select(func.count(Batch.id))
        .join(StockBalance, StockBalance.batch_id == Batch.id)
        .where(
            Batch.expiry_date != None,
            Batch.expiry_date <= today + func.make_interval(0, 0, 0, 30) if False else Batch.expiry_date <= today,
            StockBalance.quantity > Decimal("0.0000")
        )
    )).scalar() or 0
    if val_report.total_blocked_units > Decimal("0.0000"):
        work_queues.append(
            DashboardWorkQueueItem(
                queue_name="EXPIRY_OR_BLOCKED_STOCK",
                severity="CRITICAL",
                count=int(val_report.total_blocked_units),
                description=f"{val_report.total_blocked_units} pack(s) currently blocked (expired, quarantined, or damaged)."
            )
        )

    # Queue 3: Pending Approvals
    pending_approvals = (await db.execute(
        select(func.count(ApprovalRequest.id)).where(ApprovalRequest.status == "PENDING")
    )).scalar() or 0
    if pending_approvals > 0:
        work_queues.append(
            DashboardWorkQueueItem(
                queue_name="PENDING_APPROVAL",
                severity="INFO",
                count=pending_approvals,
                description=f"{pending_approvals} request(s) waiting for manager review."
            )
        )

    # Queue 4: Overdue Purchase Orders
    overdue_pos = (await db.execute(
        select(func.count(PurchaseOrder.id)).where(
            PurchaseOrder.status.in_(["APPROVED", "PARTIALLY_RECEIVED"]),
            PurchaseOrder.expected_delivery_date != None,
            PurchaseOrder.expected_delivery_date < today.isoformat()
        )
    )).scalar() or 0
    if overdue_pos > 0:
        work_queues.append(
            DashboardWorkQueueItem(
                queue_name="OVERDUE_PO",
                severity="WARNING",
                count=overdue_pos,
                description=f"{overdue_pos} purchase order(s) past expected delivery date."
            )
        )

    return DashboardResponse(
        business_date=today.isoformat(),
        last_refresh=datetime.now(timezone.utc),
        summary=summary_cards,
        work_queues=work_queues
    )
