import os
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import select

from app.core.config import settings
from app.core.database import engine, AsyncSessionLocal
from app.models.base import Base
from app.models.auth import User, Role
from app.models.unit import UnitMaster
from app.api.v1.router import api_router
from app.services.auth_service import seed_roles_and_permissions, create_user
from app.schemas.auth import UserCreate

@asynccontextmanager
async def lifespan(app: FastAPI):
    # 1. Initialize DB tables
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    # 2. Seed Roles, Permissions, and Default Launch Units
    async with AsyncSessionLocal() as session:
        await seed_roles_and_permissions(session)

        # Seed standard launch units
        units_seed = [
            ("PACK", "Pack", "COUNT", 0),
            ("CARTON", "Carton", "COUNT", 0),
            ("KG", "Kilogram", "WEIGHT", 3),
            ("G", "Gram", "WEIGHT", 2),
            ("PCS", "Pieces", "COUNT", 0),
        ]
        for code, name, dim, prec in units_seed:
            existing = (await session.execute(select(UnitMaster).where(UnitMaster.code == code))).scalar_one_or_none()
            if not existing:
                session.add(UnitMaster(code=code, name=name, dimension=dim, precision=prec, is_active=True))
        await session.commit()

        # Seed default manager user if not exists
        admin_user = (await session.execute(select(User).where(User.username == "manager"))).scalar_one_or_none()
        if not admin_user:
            await create_user(
                session,
                UserCreate(
                    username="manager",
                    password="Manager@Ayurgreen2026",
                    full_name="Branch Manager",
                    email="manager@ayurgreen.com",
                    role_names=["MANAGER"],
                    branch="MAIN_BRANCH"
                )
            )

    yield
    # Cleanup
    await engine.dispose()

app = FastAPI(
    title=settings.PROJECT_NAME,
    version=settings.VERSION,
    lifespan=lifespan,
    description="Backend API for Ayurgreen Spices & Herbals Inventory Management System"
)

# CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(api_router, prefix=settings.API_V1_STR)

# Templates & Static Files
static_dir = os.path.join(os.path.dirname(__file__), "static")
templates_dir = os.path.join(os.path.dirname(__file__), "templates")
if os.path.exists(static_dir):
    app.mount("/static", StaticFiles(directory=static_dir), name="static")

templates = Jinja2Templates(directory=templates_dir)

@app.get("/", include_in_schema=False)
@app.get("/dashboard", include_in_schema=False)
async def serve_main_dashboard(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="main_dashboard.html",
        context={"active_tab": "dashboard", "title": "Dashboard - Ayurgreen One Core"}
    )

@app.get("/overview", include_in_schema=False)
@app.get("/inventory", include_in_schema=False)
async def serve_overview(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="overview.html",
        context={"active_tab": "overview", "title": "Inventory Control Centre - Ayurgreen Spices & Herbals"}
    )

@app.get("/billing", include_in_schema=False)
@app.get("/billing-counter", include_in_schema=False)
async def serve_billing_counter(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="billing_counter.html",
        context={"active_tab": "billing", "title": "Billing Counter - Ayurgreen Spices & Herbals"}
    )

@app.get("/cash", include_in_schema=False)
@app.get("/cash-counter", include_in_schema=False)
async def serve_cash_counter(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="cash_counter.html",
        context={"active_tab": "cash-desk", "title": "Cash Counter - Ayurgreen Spices & Herbals"}
    )

@app.get("/pending-payments", include_in_schema=False)
async def serve_pending_payments(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="pending_payments.html",
        context={"active_tab": "pending-payments", "title": "Pending Payments - Ayurgreen Spices & Herbals"}
    )

@app.get("/paid-bills", include_in_schema=False)
async def serve_paid_bills(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="paid_bills.html",
        context={"active_tab": "paid-bills", "title": "Paid Bills - Ayurgreen Spices & Herbals"}
    )

@app.get("/receipts", include_in_schema=False)
async def serve_receipts(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="receipts.html",
        context={"active_tab": "receipts", "title": "Receipts - Ayurgreen Spices & Herbals"}
    )

@app.get("/refund-requests", include_in_schema=False)
async def serve_refund_requests(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="refund_requests.html",
        context={"active_tab": "refund-requests", "title": "Refund Requests - Ayurgreen Spices & Herbals"}
    )

@app.get("/super-admin", include_in_schema=False)
@app.get("/admin/users", include_in_schema=False)
@app.get("/super-admin/users", include_in_schema=False)
async def serve_super_admin_users(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="super_admin_users.html",
        context={"active_tab": "super-admin-users", "title": "User Management - Super Admin - Ayurgreen Spices & Herbals"}
    )

@app.get("/admin/users/create", include_in_schema=False)
@app.get("/super-admin/create-user", include_in_schema=False)
async def serve_super_admin_create_user(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="super_admin_create_user.html",
        context={"active_tab": "super-admin-create-user", "title": "Create User - Super Admin - Ayurgreen Spices & Herbals"}
    )

@app.get("/admin/roles", include_in_schema=False)
@app.get("/super-admin/roles", include_in_schema=False)
@app.get("/super-admin/permissions", include_in_schema=False)
async def serve_super_admin_roles(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="super_admin_permissions.html",
        context={"active_tab": "super-admin-roles", "title": "Roles & Permissions - Super Admin - Ayurgreen Spices & Herbals"}
    )

@app.get("/products", include_in_schema=False)
async def serve_products(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="products.html",
        context={"active_tab": "products", "title": "Products - Ayurgreen Spices & Herbals"}
    )

@app.get("/suppliers", include_in_schema=False)
async def serve_suppliers(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="suppliers.html",
        context={"active_tab": "suppliers", "title": "Suppliers - Ayurgreen Spices & Herbals"}
    )

@app.get("/purchase-orders", include_in_schema=False)
async def serve_purchase_orders(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="purchase_orders.html",
        context={"active_tab": "purchase-orders", "title": "Purchase Orders - Ayurgreen Spices & Herbals"}
    )

@app.get("/stock-in", include_in_schema=False)
async def serve_stock_in(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="stock_in.html",
        context={"active_tab": "stock-in", "title": "Stock In - Ayurgreen Spices & Herbals"}
    )

@app.get("/stock-out", include_in_schema=False)
async def serve_stock_out(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="stock_out.html",
        context={"active_tab": "stock-out", "title": "Stock Out & Sales Connection - Ayurgreen Spices & Herbals"}
    )

@app.get("/stock-ledger", include_in_schema=False)
async def serve_stock_ledger(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="stock_ledger.html",
        context={"active_tab": "stock-ledger", "title": "Stock Movement Ledger - Ayurgreen Spices & Herbals"}
    )

@app.get("/barcode-labels", include_in_schema=False)
async def serve_barcode_labels(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="barcode_labels.html",
        context={"active_tab": "barcode-labels", "title": "Barcode Labels & Printing - Ayurgreen Spices & Herbals"}
    )

@app.get("/batches-expiry", include_in_schema=False)
async def serve_batches_expiry(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="batches_expiry.html",
        context={"active_tab": "batches-expiry", "title": "Batches & Expiry - Ayurgreen Spices & Herbals"}
    )

@app.get("/returns-damage", include_in_schema=False)
async def serve_returns_damage(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="returns_damage.html",
        context={"active_tab": "returns-damage", "title": "Returns, Damage & Write-offs - Ayurgreen Spices & Herbals"}
    )

@app.get("/stock-audit", include_in_schema=False)
async def serve_stock_audit(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="stock_audit.html",
        context={"active_tab": "stock-audit", "title": "Physical Stock Audit - Ayurgreen Spices & Herbals"}
    )

@app.get("/data-cleanup", include_in_schema=False)
async def serve_data_cleanup(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="data_cleanup.html",
        context={"active_tab": "data-cleanup", "title": "Data Cleanup & Opening Migration - Ayurgreen Spices & Herbals"}
    )

@app.get("/reports", include_in_schema=False)
async def serve_reports(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="reports.html",
        context={"active_tab": "reports", "title": "Inventory & Purchase Reports - Ayurgreen Spices & Herbals"}
    )

@app.get("/settings", include_in_schema=False)
async def serve_settings(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="settings.html",
        context={"active_tab": "settings", "title": "Inventory Settings - Ayurgreen Spices & Herbals"}
    )

@app.get("/health", tags=["Health"])
async def health_check():
    return {
        "status": "HEALTHY",
        "service": settings.PROJECT_NAME,
        "version": settings.VERSION,
        "timezone": settings.TIMEZONE
    }
