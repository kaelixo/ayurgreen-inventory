"""Tests for the security and reliability fixes: login limit, bill price checks,
document numbering, foreign keys and the business-day clock."""
import uuid
from datetime import date, timedelta

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.core.config import Settings, settings
from app.core.clock import local_today
from app.models.purchase_order import PurchaseOrder
from app.models.supplier import Supplier
from app.services.numbering import next_document_number
from tests.conftest import get_auth_token
from tests.test_gate_d import _setup_stock


@pytest.mark.asyncio
async def test_failed_logins_are_limited(client):
    for _ in range(settings.LOGIN_MAX_FAILURES):
        bad = await client.post("/api/v1/auth/login", data={"username": "staff_test", "password": "wrong"})
        assert bad.status_code == 401
    blocked = await client.post("/api/v1/auth/login", data={"username": "staff_test", "password": "wrong"})
    assert blocked.status_code == 429
    assert "Retry-After" in blocked.headers
    # Even the right password is refused while blocked.
    right = await client.post("/api/v1/auth/login", data={"username": "staff_test", "password": "Password123!"})
    assert right.status_code == 429
    # Other users are not affected.
    assert await get_auth_token(client, "manager_test")


@pytest.mark.asyncio
async def test_successful_login_resets_failures(client):
    for _ in range(settings.LOGIN_MAX_FAILURES - 1):
        await client.post("/api/v1/auth/login", data={"username": "reader_test", "password": "wrong"})
    assert await get_auth_token(client, "reader_test")
    for _ in range(settings.LOGIN_MAX_FAILURES - 1):
        bad = await client.post("/api/v1/auth/login", data={"username": "reader_test", "password": "wrong"})
        assert bad.status_code == 401


@pytest.mark.asyncio
async def test_bill_prices_are_checked_by_server(client, db_session):
    from app.schemas.auth import UserCreate
    from app.services.auth_service import create_user

    await create_user(db_session, UserCreate(
        username="billing_price", password="Password123!", full_name="Billing", role_names=["BILLING_STAFF"]
    ))
    manager = {"Authorization": f"Bearer {await get_auth_token(client, 'manager_test')}"}
    billing = {"Authorization": f"Bearer {await get_auth_token(client, 'billing_price')}"}
    # Approved price: selling 55.00, MRP 60.00.
    product, _, _ = await _setup_stock(
        client, manager, initial_qty="10", expiry_date=(date.today() + timedelta(days=30)).isoformat()
    )

    prices = (await client.get("/api/v1/cash-bills/prices", headers=billing)).json()
    assert prices[product["sku"]] == {"price": "55.00", "mrp": "60.00"}

    def bill(price):
        return {
            "id": "BILL-" + uuid.uuid4().hex, "customer": "Walk-in", "customerName": "Walk-in", "phone": "-",
            "items": [{"name": product["name"], "sku": product["sku"], "qty": 1, "unitPrice": price}],
        }

    assert (await client.post("/api/v1/cash-bills", headers=billing, json=bill("55.00"))).status_code == 201
    above_mrp = await client.post("/api/v1/cash-bills", headers=billing, json=bill("60.01"))
    assert above_mrp.status_code == 422 and "MRP" in above_mrp.text
    below = await client.post("/api/v1/cash-bills", headers=billing, json=bill("10.00"))
    assert below.status_code == 422 and "manager" in below.text
    # A manager may give a discount, but still not above MRP.
    assert (await client.post("/api/v1/cash-bills", headers=manager, json=bill("50.00"))).status_code == 201
    assert (await client.post("/api/v1/cash-bills", headers=manager, json=bill("61.00"))).status_code == 422

    unknown = bill("55.00")
    unknown["items"][0]["sku"] = "NO-SUCH-SKU"
    assert (await client.post("/api/v1/cash-bills", headers=billing, json=unknown)).status_code == 409


@pytest.mark.asyncio
async def test_document_numbers_use_highest_per_prefix(db_session):
    from sqlalchemy import select
    from app.models.auth import User
    user = await db_session.scalar(select(User).where(User.username == "manager_test"))
    supplier = Supplier(code="NUM_SUP", name="Numbering Supplier", normalized_name="numbering supplier", created_by=user.id)
    db_session.add(supplier)
    await db_session.flush()
    for number in ("PO-2025-0007", "PO-2026-0001", "PO-2026-0003"):
        db_session.add(PurchaseOrder(po_number=number, supplier_id=supplier.id, status="DRAFT", created_by=user.id))
    await db_session.flush()

    assert await next_document_number(db_session, PurchaseOrder.po_number, "PO-2026-") == "PO-2026-0004"
    assert await next_document_number(db_session, PurchaseOrder.po_number, "PO-2027-") == "PO-2027-0001"
    # LIKE wildcards in a prefix (such as "_" in a SKU) are matched literally.
    assert await next_document_number(db_session, PurchaseOrder.po_number, "PO_2026-") == "PO_2026-0001"


@pytest.mark.asyncio
async def test_sqlite_foreign_keys_are_enforced(db_session):
    assert (await db_session.execute(text("PRAGMA foreign_keys"))).scalar() == 1
    from sqlalchemy import select
    from app.models.auth import User
    user = await db_session.scalar(select(User).where(User.username == "manager_test"))
    db_session.add(PurchaseOrder(po_number="PO-FK-0001", supplier_id=uuid.uuid4(), status="DRAFT", created_by=user.id))
    with pytest.raises(IntegrityError):
        await db_session.flush()
    await db_session.rollback()


def test_production_settings_refuse_unsafe_defaults():
    with pytest.raises(ValueError):
        Settings(ENVIRONMENT="production", SECRET_KEY="", _env_file=None)
    with pytest.raises(ValueError):
        Settings(ENVIRONMENT="production", SECRET_KEY="x" * 40, CORS_ORIGINS="*", _env_file=None)
    with pytest.raises(ValueError):
        Settings(SECRET_KEY="too-short", _env_file=None)
    prod = Settings(ENVIRONMENT="production", SECRET_KEY="x" * 40, CORS_ORIGINS="https://shop.example", _env_file=None)
    assert prod.cookie_secure is True
    assert prod.api_docs_enabled is False
    dev = Settings(ENVIRONMENT="development", SECRET_KEY="y" * 40, _env_file=None)
    assert dev.cookie_secure is False and dev.api_docs_enabled is True


def test_business_day_uses_india_time():
    from datetime import datetime, timezone
    from app.core.clock import business_tz
    utc_evening = datetime(2026, 12, 15, 19, 0, tzinfo=timezone.utc)  # 00:30 next day in India
    assert utc_evening.astimezone(business_tz()).date() == date(2026, 12, 16)
    assert isinstance(local_today(), date)
