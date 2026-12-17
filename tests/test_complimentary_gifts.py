import uuid
from decimal import Decimal
import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.auth import User
from app.models.batch import Batch, PriceVersion
from app.models.category import Category
from app.models.ledger import StockBalance
from app.models.product import Product
from app.models.unit import UnitMaster
from app.services.ledger_service import post_stock_movement


@pytest.mark.asyncio
async def test_complimentary_gift_customer_driver_care_of_and_stock_out(
    client: AsyncClient, db_session: AsyncSession
):
    login_resp = await client.post(
        "/api/v1/auth/portal/login",
        json={"username": "manager_test", "password": "Password123!"},
    )
    assert login_resp.status_code == 200

    mgr = (await db_session.execute(select(User).where(User.username == "manager_test"))).scalar_one()
    unit = (await db_session.execute(select(UnitMaster).where(UnitMaster.code == "PACK"))).scalar_one()
    cat = (await db_session.execute(select(Category))).scalars().first()
    if not cat:
        cat = Category(
            code="CCMP",
            display_name="Gift Category",
            normalized_name="gift category",
            is_active=True,
            created_by=mgr.id,
        )
        db_session.add(cat)
        await db_session.flush()

    prod = Product(
        sku="AG-CMP-001",
        name="Complimentary Spice Box",
        normalized_name="complimentary spice box",
        category_id=cat.id,
        pack_size=Decimal("100"),
        net_content_unit_id=unit.id,
        stock_unit_id=unit.id,
        is_active=True,
        is_batch_tracked=True,
        is_expiry_tracked=True,
        duplicate_review_status="APPROVED",
    )
    db_session.add(prod)
    await db_session.flush()

    batch = Batch(
        batch_code="BATCH-CMP-001",
        product_id=prod.id,
        received_quantity=Decimal("10"),
        status="ACTIVE",
        created_by=mgr.id,
    )
    db_session.add(batch)
    await db_session.flush()

    db_session.add(
        PriceVersion(
            batch_id=batch.id,
            version_number=1,
            purchase_cost=Decimal("120.00"),
            mrp=Decimal("200.00"),
            selling_price=Decimal("180.00"),
            status="APPROVED",
            approved_by=mgr.id,
        )
    )
    await post_stock_movement(
        db_session,
        idempotency_key=f"CMP-INIT-{uuid.uuid4()}",
        document_type="OPENING_BALANCE",
        source_id=batch.id,
        source_line_id=batch.id,
        product_id=prod.id,
        batch_id=batch.id,
        condition="AVAILABLE",
        location="MAIN_STORE",
        quantity_delta=Decimal("10"),
        unit_cost=Decimal("120.00"),
        user_id=mgr.id,
    )
    await db_session.commit()

    # 1. Verify /billing and /stock-out render Complimentary Gift UI
    b_page = await client.get("/billing")
    assert b_page.status_code == 200
    assert "Complimentary Gift" in b_page.text
    assert "complimentary-gift-panel" in b_page.text

    so_page = await client.get("/stock-out")
    assert so_page.status_code == 200
    assert "Complimentary Gift" in so_page.text

    # 2. Issue complimentary gift to a Customer C/O manager_test (₹0 free)
    cust_res = await client.post(
        "/api/v1/stock-controls/complimentary/issue",
        json={
            "recipient_type": "CUSTOMER",
            "recipient_name": "Lakshmi Nair",
            "recipient_ref": "+91 98470 00112",
            "care_of_staff_id": str(mgr.id),
            "items": [{"sku": "AG-CMP-001", "quantity": 2}],
        },
    )
    assert cust_res.status_code == 201
    c_data = cust_res.json()
    assert c_data["bill_number"].startswith("CMP-")
    assert c_data["recipient_type"] == "CUSTOMER"
    assert c_data["charge_amount"] == 0.0
    assert c_data["type_label"] == "Complimentary Gift"

    # 3. Issue complimentary gift to a Driver C/O manager_test (₹0 free)
    drv_res = await client.post(
        "/api/v1/stock-controls/complimentary/issue",
        json={
            "recipient_type": "DRIVER",
            "recipient_name": "Rajan George",
            "recipient_ref": "DR-00197",
            "care_of_staff_id": str(mgr.id),
            "items": [{"sku": "AG-CMP-001", "quantity": 1}],
        },
    )
    assert drv_res.status_code == 201
    d_data = drv_res.json()
    assert d_data["recipient_type"] == "DRIVER"
    assert d_data["charge_amount"] == 0.0

    # 4. Verify StockBalance deducted from 10 to 7
    bal = (
        await db_session.execute(
            select(StockBalance).where(StockBalance.product_id == prod.id, StockBalance.batch_id == batch.id)
        )
    ).scalar_one()
    assert float(bal.quantity) == 7.0

    # 5. Verify Stock Out listing includes both Complimentary Gift records
    issues_res = await client.get("/api/v1/stock-controls/complimentary/issues")
    assert issues_res.status_code == 200
    bnums = {r["bill_number"] for r in issues_res.json()}
    assert c_data["bill_number"] in bnums
    assert d_data["bill_number"] in bnums
