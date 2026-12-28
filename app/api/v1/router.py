from fastapi import APIRouter
from app.api.v1.endpoints import auth, categories, units, products
from app.api.v1.endpoints import suppliers, purchase_orders, cash_bills
from app.api.v1.endpoints.batches import router as batches_router, barcode_router
from app.api.v1.endpoints.receipts import router as receipts_router, stock_router
from app.api.v1.endpoints.stock_controls import router as stock_controls_router
from app.api.v1.endpoints.migration import router as migration_router
from app.api.v1.endpoints.reports import router as reports_router
from app.api.v1.endpoints.operations import router as operations_router
from app.api.v1.endpoints import shareholders

api_router = APIRouter()
api_router.include_router(cash_bills.router)

# Gate A — Foundation
api_router.include_router(auth.router)
api_router.include_router(categories.router)
api_router.include_router(units.router)
api_router.include_router(products.router)

# Gate B — Purchasing
api_router.include_router(suppliers.router)
api_router.include_router(purchase_orders.router)
api_router.include_router(batches_router)
api_router.include_router(barcode_router)

# Gate C — Stock Integrity
api_router.include_router(receipts_router)
api_router.include_router(stock_router)

# Gate D — Stock Controls
api_router.include_router(stock_controls_router)

# Gate E — Migration & Opening Stock
api_router.include_router(migration_router)

# Gate F — Management, Reports & Dashboard
api_router.include_router(reports_router)

# Gate G — Settings, Hardware, Operations & Cutover
api_router.include_router(operations_router)

# Shareholders Dashboard
api_router.include_router(shareholders.router)
