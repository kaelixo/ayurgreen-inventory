import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.batch import BarcodeMap, PriceVersion
from app.models.ledger import StockBalance
from app.models.product import Product


def _build_minimal_pdf(lines: list[str]) -> bytes:
    """Build a valid single-page PDF with selectable text lines (Helvetica)."""
    escaped_ops = ["BT", "/F1 10 Tf", "40 750 Td"]
    for idx, ln in enumerate(lines):
        safe = ln.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        if idx > 0:
            escaped_ops.append("0 -16 Td")
        escaped_ops.append(f"({safe}) Tj")
    escaped_ops.append("ET")
    stream_bytes = "\n".join(escaped_ops).encode("latin-1")

    objs = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
        b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>\nendobj\n",
        b"4 0 obj\n<< /Length " + str(len(stream_bytes)).encode() + b" >>\nstream\n" + stream_bytes + b"\nendstream\nendobj\n",
        b"5 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n",
    ]

    pdf = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objs:
        offsets.append(len(pdf))
        pdf.extend(obj)
    xref_start = len(pdf)
    pdf.extend(f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode())
    for off in offsets[1:]:
        pdf.extend(f"{off:010d} 00000 n \n".encode())
    pdf.extend(f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref_start}\n%%EOF\n".encode())
    return bytes(pdf)


@pytest.mark.asyncio
async def test_products_pdf_import_preview_and_commit(client: AsyncClient, db_session: AsyncSession):
    # Sign in as manager_test (seeded in test fixture)
    login_resp = await client.post(
        "/api/v1/auth/portal/login",
        json={"username": "manager_test", "password": "Password123!"},
    )
    assert login_resp.status_code == 200

    # Verify /products page renders the Import PDF button & modal
    page_resp = await client.get("/products")
    assert page_resp.status_code == 200
    assert "Import PDF" in page_resp.text
    assert "pdf-import-modal" in page_resp.text

    # 1. Build a sample PDF with 2 products (one with leading-zero barcode)
    pdf_bytes = _build_minimal_pdf([
        "SKU | Product Name | Category | Pack | Barcode | Stock | Cost | Selling Price",
        "AG-IMP-001 | Brahmi Tailam 200ml | Herbal Oils | 200 g | 0012345678905 | 25 | 180 | 260",
        "AG-IMP-002 | Triphala Churna 100g | Ayurvedic Churnas | 100 g | 8901234567890 | 10 | 90 | 140",
    ])

    preview_resp = await client.post(
        "/api/v1/products/import-pdf/preview",
        files={"file": ("catalog.pdf", pdf_bytes, "application/pdf")},
    )
    assert preview_resp.status_code == 200
    preview = preview_resp.json()
    assert len(preview["rows"]) == 2
    assert preview["rows"][0]["sku"] == "AG-IMP-001"
    assert preview["rows"][0]["barcode"] == "0012345678905"
    assert preview["rows"][0]["stock_qty"] == 25.0

    # 2. Commit the parsed rows
    commit_resp = await client.post(
        "/api/v1/products/import-pdf/commit",
        json={"rows": preview["rows"]},
    )
    assert commit_resp.status_code == 200
    summary = commit_resp.json()
    assert summary["created_products"] == 2
    assert summary["batches_created"] == 2
    assert summary["barcodes_linked"] == 2
    assert summary["stock_units_added"] == 35.0

    # 3. Verify DB records: Product, BarcodeMap (preserving leading zeros), PriceVersion, StockBalance
    p1 = (await db_session.execute(select(Product).where(Product.sku == "AG-IMP-001"))).scalar_one()
    bm1 = (await db_session.execute(select(BarcodeMap).where(BarcodeMap.product_id == p1.id))).scalar_one()
    assert bm1.barcode == "0012345678905"

    bal1 = (await db_session.execute(select(StockBalance).where(StockBalance.product_id == p1.id))).scalar_one()
    assert float(bal1.quantity) == 25.0

    pv1 = (await db_session.execute(select(PriceVersion).where(PriceVersion.batch_id == bal1.batch_id))).scalar_one()
    assert float(pv1.selling_price) == 260.0
    assert pv1.status == "APPROVED"

    # 4. Re-importing same SKU adds stock to existing product instead of failing
    preview_again = await client.post(
        "/api/v1/products/import-pdf/preview",
        files={"file": ("catalog.pdf", pdf_bytes, "application/pdf")},
    )
    assert preview_again.status_code == 200
    assert preview_again.json()["rows"][0]["exists_in_db"] is True
