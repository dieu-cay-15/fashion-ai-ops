from __future__ import annotations

import csv
import io
from datetime import date, datetime
from typing import Any

import openpyxl
from openpyxl.styles import Font, PatternFill
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Product, ProductVariant
from app.services.analytics_service import get_monthly_pnl_dashboard, upsert_daily_ad_spend
from app.services.inventory_service import adjust_stock, get_inventory_matrix


async def export_inventory_xlsx(session: AsyncSession, include_cost: bool = True) -> bytes:
    """Xuất file Excel TỒN KHO chuẩn cấu trúc bảng TỒN KHO 07/2024 để chủ shop đối chiếu hoặc đẩy lên Google Sheets."""
    data = await get_inventory_matrix(session, include_cost=include_cost)
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "TONG_KHO"

    headers = [
        "SKU",
        "TÊN SẢN PHẨM",
        "NHÓM",
        "MÀU",
        "GIÁ LẺ",
        "SZ 28/S",
        "SZ 29/M",
        "SZ 30/L",
        "SZ 31/XL",
        "SZ 32/2XL",
        "SZ 34/3XL",
        "SZ 36/4XL",
        "TỔNG TỒN",
        "ĐANG GIỮ CHỖ",
    ]
    if include_cost:
        headers.insert(4, "GIÁ VỐN")

    ws.append(headers)
    header_fill = PatternFill(start_color="1D4ED8", end_color="1D4ED8", fill_type="solid")
    header_font = Font(color="FFFFFF", bold=True)
    for cell in ws[1]:
        cell.fill = header_fill
        cell.font = header_font

    num_cols = ["28", "29", "30", "31", "32", "34", "36"]
    let_cols = ["S", "M", "L", "XL", "2XL", "3XL", "4XL"]

    for row in data["matrix"]:
        cols = num_cols if row["size_scale"] == "numeric" else let_cols
        sz_vals = [row["sizes"].get(sz, {}).get("stock", "") for sz in cols]
        line = [row["sku_code"], row["product_name"], row["category"], row["color"]]
        if include_cost:
            line.append(row["cost_price"] or 0)
        line.extend([row["retail_price"], *sz_vals, row["row_total"], row["row_reserved"]])
        ws.append(line)

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf.getvalue()


async def export_monthly_pnl_xlsx(session: AsyncSession, month: str = "2023-05") -> bytes:
    """Xuất báo cáo Tổng Hợp Tháng (`dtdk` + Xu hướng ngày) ra file Excel .xlsx để đối chiếu 1 chiều sang Google Sheets."""
    pnl = await get_monthly_pnl_dashboard(session, month=month)
    wb = openpyxl.Workbook()

    ws1 = wb.active
    ws1.title = "TONG_HOP_DTDK"
    ws1.append(["MÃ SẢN PHẨM", "SỐ ĐƠN", "SỐ SP", "TỔNG THU COD", "GIÁ VỐN", "CP VẬN CHUYỂN", "CP QUẢNG CÁO", "DỰ PHÒNG HOÀN", "HOÀN THỰC TẾ (%)", "THU VỀ DỰ KIẾN"])
    header_fill = PatternFill(start_color="0F766E", end_color="0F766E", fill_type="solid")
    header_font = Font(color="FFFFFF", bold=True)
    for cell in ws1[1]:
        cell.fill = header_fill
        cell.font = header_font

    for p in pnl["by_product"]:
        ws1.append([
            p["product_name"],
            p["orders"],
            p["units"],
            p["gross_cod"],
            p["cogs"],
            p["ship_cost"],
            p["ads_cost"],
            p["return_provision"],
            p["actual_return_rate_pct"],
            p["est_net_profit"],
        ])

    ws2 = wb.create_sheet("THEO_NGAY")
    ws2.append(["NGÀY", "SỐ ĐƠN", "SỐ SP", "TỔNG THU COD", "GIÁ VỐN", "CP SHIP", "CP ADS", "DỰ PHÒNG HOÀN", "THU VỀ DỰ KIẾN"])
    for d in pnl["daily_series"]:
        ws2.append([
            d["date"],
            d["orders"],
            d["units"],
            d["gross_cod"],
            d["cogs"],
            d["ship_cost"],
            d["ads_cost"],
            d["return_provision"],
            d["est_net_profit"],
        ])

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf.getvalue()


async def import_stock_excel(session: AsyncSession, file_bytes: bytes) -> dict[str, Any]:
    """Import phiếu nhập kho hàng loạt từ file Excel (.xlsx): cột `sku_code, color, size, inbound_qty, note`."""
    wb = openpyxl.load_workbook(io.BytesIO(file_bytes), data_only=True)
    ws = wb[wb.sheetnames[0]]
    headers = [str(ws.cell(1, c).value or "").strip().lower() for c in range(1, ws.max_column + 1)]
    idx_sku = next((i + 1 for i, h in enumerate(headers) if "sku" in h or "mã" in h), 1)
    idx_col = next((i + 1 for i, h in enumerate(headers) if "màu" in h or "color" in h), 2)
    idx_sz = next((i + 1 for i, h in enumerate(headers) if "size" in h or "sz" in h), 3)
    idx_qty = next((i + 1 for i, h in enumerate(headers) if "nhập" in h or "qty" in h or "sl" in h), 4)
    idx_note = next((i + 1 for i, h in enumerate(headers) if "ghi chú" in h or "note" in h), 5)

    updated = 0
    errors: list[str] = []
    for r in range(2, ws.max_row + 1):
        sku = str(ws.cell(r, idx_sku).value or "").strip().upper()
        if not sku:
            continue
        color = str(ws.cell(r, idx_col).value or "Mặc định").strip()
        size = str(ws.cell(r, idx_sz).value or "").strip().upper()
        raw_q = ws.cell(r, idx_qty).value
        qty = int(raw_q) if raw_q is not None and str(raw_q).strip().isdigit() else 0
        note = str(ws.cell(r, idx_note).value or "Import Excel nhập kho").strip()
        if qty <= 0:
            continue

        prod = (await session.execute(select(Product).where(Product.sku_code == sku))).scalar_one_or_none()
        if not prod:
            errors.append(f"Dòng {r}: không tìm thấy SKU '{sku}'")
            continue
        var = (
            await session.execute(
                select(ProductVariant).where(
                    ProductVariant.product_id == prod.id,
                    ProductVariant.color.ilike(color),
                    ProductVariant.size.ilike(size),
                )
            )
        ).scalar_one_or_none()
        if not var:
            var = ProductVariant(product_id=prod.id, color=color.title(), size=size, current_stock=0)
            session.add(var)
            await session.flush()

        await adjust_stock(session, variant_id=var.id, delta_inbound=qty, note=note)
        updated += 1

    wb.close()
    await session.flush()
    return {"updated_variants": updated, "errors": errors}


async def import_ad_spend_csv(session: AsyncSession, csv_text: str) -> dict[str, Any]:
    """Import chi phí quảng cáo (CP QC) theo ngày & SKU từ CSV: `date,sku_code,ads_cost_vnd,note`."""
    reader = csv.DictReader(io.StringIO(csv_text.lstrip("\ufeff")))
    prods = {p.sku_code.upper(): p.id for p in (await session.execute(select(Product))).scalars().all()}
    imported = 0
    errors: list[str] = []

    for idx, row in enumerate(reader, start=2):
        raw_d = (row.get("date") or row.get("spend_date") or row.get("ngay") or "").strip()
        raw_sku = (row.get("sku_code") or row.get("sku") or "").strip().upper()
        raw_cost = (row.get("ads_cost_vnd") or row.get("cp_qc") or row.get("cost") or "0").strip().replace(",", "").replace(".", "")
        note = (row.get("note") or row.get("ghi_chu") or "Import CSV CP QC").strip()

        if not raw_d:
            continue
        parsed_d = None
        for fmt in ("%Y-%m-%d", "%d/%m/%Y"):
            try:
                parsed_d = datetime.strptime(raw_d, fmt).date()
                break
            except ValueError:
                continue
        if not parsed_d:
            errors.append(f"Dòng {idx}: sai định dạng ngày '{raw_d}'")
            continue

        pid = prods.get(raw_sku) if raw_sku else None
        try:
            cost_val = int(raw_cost)
        except ValueError:
            errors.append(f"Dòng {idx}: sai giá trị chi phí '{raw_cost}'")
            continue

        await upsert_daily_ad_spend(session, spend_date=parsed_d, ads_cost_vnd=cost_val, product_id=pid, note=note)
        imported += 1

    await session.flush()
    return {"imported_rows": imported, "errors": errors}
