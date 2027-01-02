from app.core.clock import local_today
from datetime import date, datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from app.services.operations_service import get_or_create_branch_settings
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_current_user
from app.core.database import get_db
from app.core.rbac import can_access_path, get_primary_role_code
from app.models.auth import User
from app.models.batch import Batch, PriceVersion
from app.models.cash_bill import CashBill
from app.models.ledger import StockBalance, StockMovement
from app.models.product import Product
from app.schemas.stock_control import SaleEventCreate
from app.services.auth_service import get_role_matrix, get_user_extra_modules
from app.services.sale_service import process_sale_event

router = APIRouter(prefix="/cash-bills", tags=["Billing & Cash"])
BillId = Annotated[str, StringConstraints(pattern=r"^BILL-[0-9a-f]{32}$")]
BillText = Annotated[str, StringConstraints(max_length=300)]


class CashBillLine(BaseModel):
    name: BillText
    sku: Annotated[str, StringConstraints(min_length=1, max_length=100)]
    qty: Decimal = Field(gt=0, max_digits=12, decimal_places=4)
    unitPrice: Decimal = Field(gt=0, max_digits=12, decimal_places=4)


class CashBillCreate(BaseModel):
    id: BillId
    customer: BillText
    customerName: BillText
    phone: BillText
    customerLabel: BillText = ""
    visit: BillText = ""
    visitDriver: BillText = ""
    driver: BillText = ""
    driverName: BillText = ""
    driverId: BillText = ""
    group: BillText = ""
    guide: BillText = ""
    entry_staffName: BillText = ""
    orderNo: BillText | None = None
    discountType: Literal["NONE", "PERCENT", "CASH"] = "NONE"
    discountValue: Decimal = Field(default=Decimal("0"), ge=0, max_digits=12, decimal_places=2)
    items: list[CashBillLine] = Field(min_length=1, max_length=100)


class CashPayment(BaseModel):
    method: Literal["Cash", "UPI", "Card", "Split"]


def bill_response(bill: CashBill):
    return {
        **bill.details,
        "id": bill.id,
        "billNo": bill.id,
        "version": "Version 1",
        "staff": bill.details["billing_staffName"],
        "counter": "C01",
        "sentAt": bill.created_at.replace(tzinfo=timezone.utc),
        "status": "Paid" if bill.paid_at else "Awaiting payment",
        "paidAt": bill.paid_at.replace(tzinfo=timezone.utc) if bill.paid_at else None,
        "paymentMethod": bill.payment_method,
        "receiptNo": f"RCPT-{bill.id[5:]}" if bill.paid_at else None,
    }


async def check_access(db: AsyncSession, user: User, action: str):
    role = get_primary_role_code(user)
    rows = await get_role_matrix(db, role)
    extras = await get_user_extra_modules(db, user.id)
    billing = can_access_path(role, rows, "/billing", extras)
    cash = can_access_path(role, rows, "/cash-counter", extras)
    permissions = next((row for row in rows if row["module"] == "Billing & cash"), {})
    manager = role in ("MANAGER", "SUPER_ADMIN")
    allowed = {
        "view": billing or cash,
        "send": billing and (manager or permissions.get("createEdit") == "Allowed"),
        "pay": cash and (manager or permissions.get("approve") == "Allowed"),
    }
    if not allowed[action]:
        raise HTTPException(403, "Your account does not have permission for this bill action.")


SALEABLE_BLOCKED_STATUSES = ("EXPIRED", "QUARANTINED", "WRITTEN_OFF")


async def price_limits(db: AsyncSession, product: Product) -> tuple[Decimal | None, Decimal | None]:
    """(lowest allowed price, highest allowed price) for a product.

    When the product has a Default Selling Price configured, billing uses ONLY that price.
    Otherwise falls back to approved batch selling price / latest movement cost.
    """
    if product.default_selling_price is not None and product.default_selling_price > 0:
        return product.default_selling_price.quantize(Decimal("0.01")), None
    floor, ceiling = (await db.execute(
        select(func.min(PriceVersion.selling_price), func.max(PriceVersion.mrp))
        .join(Batch, Batch.id == PriceVersion.batch_id)
        .where(
            Batch.product_id == product.id,
            PriceVersion.status == "APPROVED",
            or_(Batch.expiry_date.is_(None), Batch.expiry_date >= local_today()),
            Batch.status.not_in(SALEABLE_BLOCKED_STATUSES),
        )
    )).one()
    if floor is None:
        floor = await db.scalar(
            select(StockMovement.unit_cost_snapshot)
            .where(StockMovement.product_id == product.id,
                   StockMovement.unit_cost_snapshot.is_not(None))
            .order_by(StockMovement.posted_at.desc())
            .limit(1)
        )
    return floor, ceiling


async def check_line_prices(db: AsyncSession, user: User, lines: list[CashBillLine]):
    """Reject prices the server does not recognise, instead of trusting the browser.

    Never above the approved MRP; not below the approved price unless a manager sends the bill.
    """
    is_manager = get_primary_role_code(user) in ("MANAGER", "SUPER_ADMIN")
    for line in lines:
        product = await db.scalar(
            select(Product).where(Product.sku == line.sku, Product.is_active.is_(True))
        )
        if product is None:
            raise HTTPException(409, f"Active inventory product not found for {line.sku}.")
        floor, ceiling = await price_limits(db, product)
        if ceiling is not None and line.unitPrice > ceiling:
            raise HTTPException(422, f"Price {line.unitPrice} for {line.sku} is above the MRP {ceiling}.")
        if floor is None:
            if not is_manager:
                raise HTTPException(422, f"{line.sku} has no approved price yet. Ask a manager to set one.")
        elif line.unitPrice < floor and not is_manager:
            raise HTTPException(
                422, f"Price {line.unitPrice} for {line.sku} is below the approved price {floor}. "
                     "A manager must send discounted bills."
            )


@router.get("/prices")
async def list_bill_prices(
    db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)
):
    """Server price list for the billing screen: {sku: {price, mrp}}."""
    await check_access(db, user, "view")
    products = await db.scalars(select(Product).where(Product.is_active.is_(True)))
    prices = {}
    for product in products:
        floor, ceiling = await price_limits(db, product)
        prices[product.sku] = {
            "price": str(floor) if floor is not None else None,
            "mrp": str(ceiling) if ceiling is not None else None,
        }
    return prices


@router.get("")
async def list_cash_bills(
    db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)
):
    await check_access(db, user, "view")
    bills = await db.scalars(select(CashBill).order_by(CashBill.created_at.desc()))
    return [bill_response(bill) for bill in bills]


@router.post("", status_code=201)
async def send_cash_bill(
    data: CashBillCreate, db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    await check_access(db, user, "send")
    await check_line_prices(db, user, data.items)
    details = data.model_dump(mode="json", exclude={"id", "items"})
    details["billing_staffName"] = user.full_name
    items = []
    for line in data.items:
        amount = (line.qty * line.unitPrice).quantize(Decimal("0.01"))
        items.append({**line.model_dump(mode="json"), "amount": str(amount), "total": str(amount)})
    subtotal = sum(Decimal(item["amount"]) for item in items)
    discount_amount = Decimal("0.00")
    if data.discountType == "PERCENT":
        if data.discountValue > Decimal("100"):
            raise HTTPException(422, "Percentage discount cannot exceed 100%.")
        discount_amount = (subtotal * data.discountValue / Decimal("100")).quantize(Decimal("0.01"))
    elif data.discountType == "CASH":
        if data.discountValue > subtotal:
            raise HTTPException(422, "Cash discount cannot exceed bill subtotal.")
        discount_amount = data.discountValue.quantize(Decimal("0.01"))
    after_discount = (subtotal - discount_amount).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if after_discount <= 0:
        raise HTTPException(422, "Bill total after discount must be greater than zero.")

    branch_cfg = await get_or_create_branch_settings(db)
    gst_rate = Decimal(str(branch_cfg.gst_rate_percent or 0)).quantize(Decimal("0.01"))
    gst_inclusive = bool(branch_cfg.gst_inclusive)
    store_gstin = branch_cfg.gstin or ""

    if gst_rate > 0:
        if gst_inclusive:
            total_tax = (after_discount * gst_rate / (Decimal("100") + gst_rate)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            cgst = (total_tax / Decimal("2")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            sgst = (total_tax / Decimal("2")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            taxable_amount = (after_discount - total_tax).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            total = after_discount
        else:
            taxable_amount = after_discount
            total_tax = (after_discount * gst_rate / Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            cgst = (total_tax / Decimal("2")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            sgst = (total_tax - cgst).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            total = (after_discount + total_tax).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    else:
        taxable_amount = after_discount
        total_tax = Decimal("0.00")
        cgst = Decimal("0.00")
        sgst = Decimal("0.00")
        total = after_discount

    details.update(
        items=items,
        subtotal=str(subtotal),
        discount=str(discount_amount),
        discountType=data.discountType,
        discountValue=str(data.discountValue),
        gstRate=str(gst_rate),
        gstInclusive=gst_inclusive,
        gstin=store_gstin,
        taxableAmount=str(taxable_amount),
        cgst=str(cgst),
        sgst=str(sgst),
        totalTax=str(total_tax),
        amount=str(total),
    )
    bill = await db.get(CashBill, data.id)
    if bill is None:
        bill = CashBill(id=data.id, details=details)
        db.add(bill)
        try:
            await db.commit()
        except IntegrityError:
            await db.rollback()
            bill = await db.get(CashBill, data.id)
            if bill is None:
                raise
    if bill.details != details:
        raise HTTPException(409, "This bill reference already has different details.")
    return bill_response(bill)


@router.post("/{bill_id}/payment")
async def pay_cash_bill(
    bill_id: BillId, payment: CashPayment, db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    await check_access(db, user, "pay")
    paid_at = datetime.now(timezone.utc)
    # Claim the bill before updating stock. Both changes commit in the same transaction.
    claim = await db.execute(
        update(CashBill).where(CashBill.id == bill_id, CashBill.paid_at.is_(None))
        .values(paid_at=paid_at, payment_method=payment.method)
    )
    bill = await db.get(CashBill, bill_id)
    if bill is None:
        raise HTTPException(404, "Bill not found.")
    if claim.rowcount == 0:
        return {**bill_response(bill), "alreadyPaid": True}

    for index, item in enumerate(bill.details["items"], start=1):
        product = await db.scalar(
            select(Product).where(Product.sku == item["sku"], Product.is_active.is_(True))
        )
        if product is None:
            raise HTTPException(409, f"Active inventory product not found for {item['sku']}.")
        balances = await db.scalars(
            select(StockBalance).join(Batch, Batch.id == StockBalance.batch_id)
            .where(
                StockBalance.product_id == product.id,
                StockBalance.condition == "AVAILABLE",
                StockBalance.location == "MAIN_STORE",
                StockBalance.quantity > 0,
                or_(Batch.expiry_date.is_(None), Batch.expiry_date >= local_today()),
                Batch.status.not_in(SALEABLE_BLOCKED_STATUSES),
            )
            .order_by(Batch.expiry_date.asc().nulls_last(), StockBalance.batch_id)
            .with_for_update()
        )
        remaining = Decimal(item["qty"])
        for balance in balances:
            quantity = min(remaining, balance.quantity)
            await process_sale_event(db, SaleEventCreate(
                external_bill_id=bill_id,
                line_id=f"{index}-{balance.batch_id}",
                product_id=product.id,
                batch_id=balance.batch_id,
                quantity=quantity,
                price_snapshot=Decimal(item["unitPrice"]),
                is_paid=True,
                paid_at=paid_at,
            ), user.id, commit=False)
            remaining -= quantity
            if remaining == 0:
                break
        if remaining:
            raise HTTPException(409, f"Insufficient saleable stock for {item['sku']}.")
    await db.commit()
    return {**bill_response(bill), "alreadyPaid": False}


@router.delete("/{bill_id}")
async def delete_unpaid_cash_bill(
    bill_id: BillId,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    await check_access(db, user, "pay")
    bill = await db.get(CashBill, bill_id)
    if bill is None:
        raise HTTPException(404, "Bill not found.")
    if bill.paid_at is not None:
        raise HTTPException(409, "Paid bills cannot be deleted.")
    await db.delete(bill)
    await db.commit()
    return {"deleted": True, "id": bill_id}
