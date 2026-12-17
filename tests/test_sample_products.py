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
async def test_staff_sample_product_billing_stock_out_and_quota(
    client: AsyncClient, db_session: AsyncSession
):
    # 1. Sign in as manager_test
    login_resp = await client.post(
        "/api/v1/auth/portal/login",
        json={"username": "manager_test", "password": "Password123!"},
    )
    assert login_resp.status_code == 200

    mgr = (await db_session.execute(select(User).where(User.username == "manager_test"))).scalar_one()

    # Ensure a product + batch + stock balance of 10 units exists
    unit = (await db_session.execute(select(UnitMaster).where(UnitMaster.code == "PACK"))).scalar_one()
    cat = (await db_session.execute(select(Category))).scalars().first()
    if not cat:
        cat = Category(
            code="CSMP",
            display_name="Sample Category",
            normalized_name="sample category",
            is_active=True,
            created_by=mgr.id,
        )
        db_session.add(cat)
        await db_session.flush()

    prod = Product(
        sku="AG-SMP-001",
        name="Sample Herbal Oil",
        normalized_name="sample herbal oil",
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
        batch_code="BATCH-SMP-001",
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
            purchase_cost=Decimal("100.00"),
            mrp=Decimal("150.00"),
            selling_price=Decimal("140.00"),
            status="APPROVED",
            approved_by=mgr.id,
        )
    )
    await post_stock_movement(
        db_session,
        idempotency_key=f"SMP-INIT-{uuid.uuid4()}",
        document_type="OPENING_BALANCE",
        source_id=batch.id,
        source_line_id=batch.id,
        product_id=prod.id,
        batch_id=batch.id,
        condition="AVAILABLE",
        location="MAIN_STORE",
        quantity_delta=Decimal("10"),
        unit_cost=Decimal("100.00"),
        user_id=mgr.id,
    )
    await db_session.commit()

    # 2. Verify /billing and /stock-out render the Sample Product & Quota UI
    billing_page = await client.get("/billing")
    assert billing_page.status_code == 200
    assert "Sample Product (Staff)" in billing_page.text
    assert "sample-staff-panel" in billing_page.text

    stock_out_page = await client.get("/stock-out")
    assert stock_out_page.status_code == 200
    assert "Staff Sample Count" in stock_out_page.text
    assert "Sample Product" in stock_out_page.text

    # 3. Set sample limit = 2 for manager_test
    quota_res = await client.put(
        f"/api/v1/stock-controls/samples/quotas/{mgr.id}",
        json={"sample_limit": 2},
    )
    assert quota_res.status_code == 200
    assert quota_res.json()["sample_limit"] == 2
    assert quota_res.json()["samples_remaining"] == 2

    # 4. Bill 2 sample units from Billing -> deducts stock & marks Sample Product
    issue_res = await client.post(
        "/api/v1/stock-controls/samples/issue",
        json={
            "staff_user_id": str(mgr.id),
            "source": "BILLING",
            "items": [{"sku": "AG-SMP-001", "quantity": 2}],
        },
    )
    assert issue_res.status_code == 201
    issued = issue_res.json()
    assert issued["bill_number"].startswith("SMP-")
    assert issued["type_label"] == "Sample Product"
    assert issued["samples_taken"] == 2
    assert issued["samples_remaining"] == 0

    # Verify StockBalance decreased from 10 to 8
    bal = (
        await db_session.execute(
            select(StockBalance).where(StockBalance.product_id == prod.id, StockBalance.batch_id == batch.id)
        )
    ).scalar_one()
    assert float(bal.quantity) == 8.0

    # 5. Exceeding the sample limit is blocked
    over_res = await client.post(
        "/api/v1/stock-controls/samples/issue",
        json={
            "staff_user_id": str(mgr.id),
            "source": "BILLING",
            "items": [{"sku": "AG-SMP-001", "quantity": 1}],
        },
    )
    assert over_res.status_code == 400
    assert "Sample limit exceeded" in over_res.json()["detail"]

    # 6. Stock Out sample issues endpoint shows the Sample Product record
    issues_list = await client.get("/api/v1/stock-controls/samples/issues")
    assert issues_list.status_code == 200
    assert any(r["bill_number"] == issued["bill_number"] and r["type_label"] == "Sample Product" for r in issues_list.json())
