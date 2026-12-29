from __future__ import annotations

from datetime import date

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.db.database import Base, get_db
from app.etl.import_sheets import run_full_seed
from app.integrations.facebook import contains_phone_number, extract_phone_number, mask_phone
from app.main import app


@pytest_asyncio.fixture(scope="module")
async def test_client(tmp_path_factory):
    db_file = tmp_path_factory.mktemp("db") / "test_fashion_ops_v2.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_file.as_posix()}", future=True)
    SessionMaker = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async with SessionMaker() as session:
        seed_result = await run_full_seed(session)
        assert seed_result["inventory"]["imported_products"] >= 20
        assert seed_result["orders"]["imported_orders"] >= 100
        assert seed_result["payroll"]["imported_shifts"] >= 50

    async def override_get_db():
        async with SessionMaker() as s:
            yield s

    app.dependency_overrides[get_db] = override_get_db
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield client

    app.dependency_overrides.clear()
    await engine.dispose()


async def _login_headers(client: AsyncClient, staff_code: str, password: str) -> dict[str, str]:
    resp = await client.post("/api/auth/login", json={"staff_code": staff_code, "password": password})
    assert resp.status_code == 200
    token = resp.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def test_phone_detection_and_pii_masking():
    assert contains_phone_number("Lấy 2 quần gửi số 0912.345.678 nhé shop")
    assert extract_phone_number("SĐT của anh là 0987-654-321") == "0987654321"
    assert not contains_phone_number("Quần bò giá 359000đ mua 2 cái 600000đ")
    assert mask_phone("0916931869") == "091***1869"


@pytest.mark.asyncio
async def test_jwt_auth_and_3_role_rbac(test_client: AsyncClient):
    # Unauthenticated request must return 401
    unauth = await test_client.get("/api/inventory/matrix")
    assert unauth.status_code == 401

    admin_h = await _login_headers(test_client, "admin", "admin123")
    qa_h = await _login_headers(test_client, "gia", "qa123")
    kho_h = await _login_headers(test_client, "hang", "kho123")

    # Admin can access Analytics P&L, BI Chatbot & cost_price
    assert (await test_client.get("/api/analytics/monthly", headers=admin_h)).status_code == 200
    inv_admin = (await test_client.get("/api/inventory/matrix", headers=admin_h)).json()
    assert inv_admin["matrix"][0]["cost_price"] is not None

    # QA/Sale & Warehouse MUST get 403 on Analytics P&L, BI Chatbot, Settings, and Admin Audit
    assert (await test_client.get("/api/analytics/monthly", headers=qa_h)).status_code == 403
    assert (await test_client.get("/api/analytics/monthly", headers=kho_h)).status_code == 403
    assert (await test_client.post("/api/chatbots/bi-analyst", json={"question": "test"}, headers=qa_h)).status_code == 403
    assert (await test_client.get("/api/settings", headers=kho_h)).status_code == 403

    # Warehouse & QA must NOT see cost_price in Inventory Matrix
    inv_kho = (await test_client.get("/api/inventory/matrix", headers=kho_h)).json()
    assert inv_kho["matrix"][0]["cost_price"] is None

    # Non-Admin Payroll only returns their OWN row (is_self_only = True)
    pay_qa = (await test_client.get("/api/payroll/dashboard", headers=qa_h)).json()
    assert pay_qa["is_self_only"] is True
    assert len(pay_qa["payroll_rows"]) == 1
    assert pay_qa["payroll_rows"][0]["staff_code"] == "gia"
    assert pay_qa["audit_queue"] == []


@pytest.mark.asyncio
async def test_reserved_stock_carriers_ghtk_push_and_return_restock(test_client: AsyncClient):
    admin_h = await _login_headers(test_client, "admin", "admin123")
    inv = (await test_client.get("/api/inventory/matrix?search=QJ003", headers=admin_h)).json()
    row = inv["matrix"][0]
    size_key = next((sz for sz, info in row["sizes"].items() if info["stock"] >= 6), next(iter(row["sizes"].keys())))
    variant_id = row["sizes"][size_key]["variant_id"]
    stock_initial = row["sizes"][size_key]["stock"]

    # 1. Create Draft Order (push_ghtk_now=False) -> MUST reserve 2 units (anti-oversell) without deducting current_stock yet
    draft_resp = await test_client.post(
        "/api/orders",
        headers=admin_h,
        json={
            "recipient_name": "Khách Giữ Chỗ",
            "recipient_phone": "0988777666",
            "recipient_address": "Cầu Giấy, Hà Nội",
            "province": "Hà Nội",
            "items": [{"product_id": row["product_id"], "color": row["color"], "size": size_key, "qty": 2}],
            "carrier": "ghtk",
            "push_ghtk_now": False,
        },
    )
    assert draft_resp.status_code == 200
    ddata = draft_resp.json()
    assert ddata["stock_reserved"] is True
    assert ddata["cod_amount"] == 600000

    inv_reserved = (await test_client.get("/api/inventory/matrix?search=QJ003", headers=admin_h)).json()
    cell_after_draft = next(info for r in inv_reserved["matrix"] for info in r["sizes"].values() if info["variant_id"] == variant_id)
    assert cell_after_draft["stock"] == stock_initial
    assert cell_after_draft["reserved"] == 2
    assert cell_after_draft["available"] == stock_initial - 2

    # 2. Push Draft Order to GHTK -> releases reserved_stock and deducts real current_stock by 2
    push_resp = await test_client.post(f"/api/orders/{ddata['order_id']}/push-ghtk", headers=admin_h)
    assert push_resp.status_code == 200
    ghtk_label = push_resp.json()["ghtk_label"]
    assert ghtk_label.startswith("S1.DEMO.")

    inv_pushed = (await test_client.get("/api/inventory/matrix?search=QJ003", headers=admin_h)).json()
    cell_after_push = next(info for r in inv_pushed["matrix"] for info in r["sizes"].values() if info["variant_id"] == variant_id)
    assert cell_after_push["stock"] == stock_initial - 2
    assert cell_after_push["reserved"] == 0

    # 3. GHTK Webhook status_id=21 (Hoàn kho) -> automatically restocks +2
    wh = await test_client.post(
        "/api/webhooks/ghtk",
        data={"label_id": ghtk_label, "partner_id": ddata["order_code"], "status_id": "21", "reason": "Hoàn hàng về kho"},
    )
    assert wh.status_code == 200
    assert wh.json()["restocked_qty"] == 2

    # 4. External carrier (GHN) order dispatch works cleanly
    ghn_resp = await test_client.post(
        "/api/orders",
        headers=admin_h,
        json={
            "recipient_name": "Khách GHN",
            "recipient_phone": "0977111222",
            "recipient_address": "Quận 1, HCM",
            "province": "Hồ Chí Minh",
            "items": [{"product_id": row["product_id"], "color": row["color"], "size": size_key, "qty": 1}],
            "carrier": "ghn",
            "external_tracking_code": "GHN-TEST-999",
            "push_ghtk_now": True,
        },
    )
    assert ghn_resp.status_code == 200
    assert ghn_resp.json()["carrier"] == "ghn"
    assert ghn_resp.json()["status"] == "delivering"


@pytest.mark.asyncio
async def test_vision_ad_referral_hybrid_gate_and_3_chatbots(test_client: AsyncClient):
    admin_h = await _login_headers(test_client, "admin", "admin123")
    qa_h = await _login_headers(test_client, "gia", "qa123")

    # 1. FB Ad Referral + Comment with phone -> auto-hide + Hybrid gate holds order_confirm as pending_approval!
    sim_cmt = await test_client.post(
        "/api/inbox/simulator/send",
        headers=qa_h,
        json={
            "customer_name": "Anh Hùng Pilot",
            "channel": "fb_comment",
            "fb_ad_id": "AD_QJ003_THEU_01",
            "content": "Shop ơi mẫu này 1m67 65kg lấy 2 màu 0912888999 gửi Hà Nội nhé",
        },
    )
    assert sim_cmt.status_code == 200
    sdata = sim_cmt.json()
    assert sdata["is_hidden_comment"] is True
    assert sdata["matched_product_id"] is not None
    assert sdata["ai_message"]["draft_status"] == "pending_approval"  # Hybrid gate enforces staff approval!
    assert "30" in sdata["ai_message"]["content"]
    assert "600.000đ" in sdata["ai_message"]["content"]

    # 2. Vision image attachment matching
    sim_vis = await test_client.post(
        "/api/inbox/simulator/send",
        headers=qa_h,
        json={
            "customer_name": "Chị Lan Vision",
            "channel": "web_simulator",
            "content": "Mẫu trong ảnh này bao nhiêu tiền shop?",
            "attachments": ["https://demo.shop/images/sip_nam_adidas_den.jpg"],
        },
    )
    assert sim_vis.status_code == 200
    v_tools = [t["tool"] for t in sim_vis.json()["ai_message"]["tool_calls"]]
    assert "vision_product_match" in v_tools

    # 3. Logistics Chatbot #2 & BI Analyst Chatbot #3
    staff_log = await test_client.post(
        "/api/chatbots/logistics",
        headers=admin_h,
        json={"message": "Lọc các đơn GHTK đang delay hoặc hoàn hôm nay", "mode": "internal_staff"},
    )
    assert staff_log.status_code == 200
    assert staff_log.json()["problematic"]["problematic_count"] >= 1

    bi_sim = await test_client.post(
        "/api/chatbots/bi-analyst",
        headers=admin_h,
        json={"question": "Nếu giảm hoàn xuống 12% thì lãi thêm bao nhiêu?", "month": "2023-05"},
    )
    assert bi_sim.status_code == 200
    assert "12%" in bi_sim.json()["reply"]


@pytest.mark.asyncio
async def test_qa_review_admin_audit_penalty_and_excel_csv_exports(test_client: AsyncClient):
    admin_h = await _login_headers(test_client, "admin", "admin123")
    qa_h = await _login_headers(test_client, "gia", "qa123")

    conv_list = (await test_client.get("/api/inbox/conversations", headers=qa_h)).json()
    detail = (await test_client.get(f"/api/inbox/conversations/{conv_list[0]['id']}", headers=qa_h)).json()
    ai_msg = next(m for m in detail["messages"] if m["sender_type"].startswith("ai_"))

    # QA submits a review
    qa_resp = await test_client.post(
        "/api/payroll/qa-review",
        headers=qa_h,
        json={
            "message_id": ai_msg["id"],
            "verdict": "accurate",
            "error_category": "none",
        },
    )
    assert qa_resp.status_code == 200
    review_id = qa_resp.json()["review_id"]

    # Admin Audits it and flags missed_error -> deducts 5,000đ penalty from QA payroll!
    audit_resp = await test_client.post(
        "/api/payroll/qa-audit",
        headers=admin_h,
        json={"review_id": review_id, "audit_status": "missed_error", "audit_note": "Bỏ sót kiểm tra tồn kho"},
    )
    assert audit_resp.status_code == 200
    assert audit_resp.json()["audit_penalty_vnd"] == 5000

    pay_admin = (await test_client.get("/api/payroll/dashboard", headers=admin_h)).json()
    gia_row = next(r for r in pay_admin["payroll_rows"] if r["staff_code"] == "gia")
    assert gia_row["audit_penalty"] >= 5000

    # Excel exports (.xlsx) & CSV Ad Spend Import
    inv_xlsx = await test_client.get("/api/excel/inventory-export", headers=admin_h)
    assert inv_xlsx.status_code == 200
    assert inv_xlsx.content[:2] == b"PK"  # Valid ZIP/XLSX magic header

    pnl_xlsx = await test_client.get("/api/excel/monthly-pnl-export?month=2023-05", headers=admin_h)
    assert pnl_xlsx.status_code == 200
    assert pnl_xlsx.content[:2] == b"PK"

    csv_payload = "date,sku_code,ads_cost_vnd,note\n2023-05-01,QJ003_THEU,750000,Test CSV Ads\n"
    ad_csv_resp = await test_client.post(
        "/api/analytics/ad-spend-csv",
        headers=admin_h,
        files={"file": ("ads.csv", csv_payload.encode("utf-8"), "text/csv")},
    )
    assert ad_csv_resp.status_code == 200
    assert ad_csv_resp.json()["imported_rows"] == 1


@pytest.mark.asyncio
async def test_v3_omnichannel_round_robin_zalo_shopee_tiktok_and_safety_stock(test_client: AsyncClient):
    admin_h = await _login_headers(test_client, "admin", "admin123")

    # 1. Verify all 5 omnichannel sales channels are seeded
    ch_resp = await test_client.get("/api/channels", headers=admin_h)
    assert ch_resp.status_code == 200
    codes = {c["channel_code"] for c in ch_resp.json()}
    assert {"FB_PAGE_CHINH", "FB_PAGE_SALE", "ZALO_OA_SHOP", "SHOPEE_MALL", "TIKTOK_SHOP"}.issubset(codes)

    # 2. Zalo OA Webhook idempotency + Round-Robin assignment across 2 new Zalo users
    z1 = await test_client.post(
        "/api/webhooks/zalo",
        json={"oa_id": "zalo_oa_200001", "sender": {"id": "zalo_u_101", "name": "Zalo User A"}, "message": {"msg_id": "zm_101", "text": "Hỏi size QJ003 1m70 68kg"}},
    )
    assert z1.status_code == 200
    assert z1.json()["status"] == "EVENT_RECEIVED"
    staff_1 = z1.json()["assigned_staff_id"]
    assert staff_1 is not None

    # Duplicate msg_id must be ignored cleanly
    z1_dup = await test_client.post(
        "/api/webhooks/zalo",
        json={"oa_id": "zalo_oa_200001", "sender": {"id": "zalo_u_101", "name": "Zalo User A"}, "message": {"msg_id": "zm_101", "text": "Hỏi size QJ003 1m70 68kg"}},
    )
    assert z1_dup.status_code == 200
    assert z1_dup.json()["status"] == "duplicate_ignored"

    z2 = await test_client.post(
        "/api/webhooks/zalo",
        json={"oa_id": "zalo_oa_200001", "sender": {"id": "zalo_u_102", "name": "Zalo User B"}, "message": {"msg_id": "zm_102", "text": "Shop tư vấn combo quần bò"}},
    )
    assert z2.status_code == 200
    staff_2 = z2.json()["assigned_staff_id"]
    assert staff_2 is not None
    assert staff_2 != staff_1  # Round-Robin rotated to next assigned staff

    # 3. Shopee Marketplace order webhook -> platform_fee_vnd + idempotency + Safety Stock sync
    sp_payload = {
        "external_order_id": "SPX-V3-TEST-001",
        "shop_id": "shopee_shop_300001",
        "sku_code": "QJ003_THEU",
        "color": "Đậm",
        "size": "31",
        "qty": 1,
        "buyer_name": "Khách Shopee Test",
        "province": "Hồ Chí Minh",
    }
    sp1 = await test_client.post("/api/webhooks/marketplace/shopee", json=sp_payload)
    assert sp1.status_code == 200
    assert sp1.json()["status"] == "processed"
    assert sp1.json()["platform_fee_vnd"] > 0

    sp_dup = await test_client.post("/api/webhooks/marketplace/shopee", json=sp_payload)
    assert sp_dup.status_code == 200
    assert sp_dup.json()["status"] == "duplicate_ignored"

    sync_resp = await test_client.post("/api/channels/sync-marketplace-stock", headers=admin_h)
    assert sync_resp.status_code == 200
    assert sync_resp.json()["pushed_items"] > 0

    # 4. Omnichannel P&L & Chatbot #3 channel comparison
    pnl = (await test_client.get("/api/analytics/monthly?month=all", headers=admin_h)).json()
    assert pnl["kpi"]["total_platform_fee"] > 0
    assert len(pnl["by_channel"]) >= 4

    bi_ch = await test_client.post(
        "/api/chatbots/bi-analyst",
        headers=admin_h,
        json={"question": "So sánh doanh thu, phí sàn và lãi ròng giữa các kênh FB, Zalo, Shopee, TikTok", "month": "all"},
    )
    assert bi_ch.status_code == 200
    assert len(bi_ch.json()["table_data"]) >= 4
    assert "Phí sàn" in bi_ch.json()["table_data"][0]


@pytest.mark.asyncio
async def test_v3_staff_crud_and_system_audit_logs(test_client: AsyncClient):
    admin_h = await _login_headers(test_client, "admin", "admin123")
    qa_h = await _login_headers(test_client, "gia", "qa123")

    # Non-admin must get 403 on Staff CRUD & Monitoring
    assert (await test_client.get("/api/admin/staff", headers=qa_h)).status_code == 403
    assert (await test_client.get("/api/monitoring/overview", headers=qa_h)).status_code == 403

    # Admin creates new staff account
    cr = await test_client.post(
        "/api/admin/staff",
        headers=admin_h,
        json={"staff_code": "linh_v3", "full_name": "Linh Sale v3", "password": "secret123", "role": "sale", "hourly_rate": 32000},
    )
    assert cr.status_code == 200
    new_id = cr.json()["id"]

    # New staff can login
    login_ok = await test_client.post("/api/auth/login", json={"staff_code": "linh_v3", "password": "secret123"})
    assert login_ok.status_code == 200

    # Admin disables staff -> login fails with 401
    upd = await test_client.patch(f"/api/admin/staff/{new_id}", headers=admin_h, json={"is_active": False, "role": "qa_reviewer"})
    assert upd.status_code == 200
    assert upd.json()["is_active"] is False

    login_blocked = await test_client.post("/api/auth/login", json={"staff_code": "linh_v3", "password": "secret123"})
    assert login_blocked.status_code == 401

    # Audit log captured staff_create & staff_update
    logs = (await test_client.get("/api/monitoring/audit-logs", headers=admin_h)).json()
    actions = {l["action"] for l in logs}
    assert "staff_create" in actions
    assert "staff_update" in actions


@pytest.mark.asyncio
async def test_v3_dlq_retry_telegram_daily_pnl_and_openai_budget_guardrail(test_client: AsyncClient):
    admin_h = await _login_headers(test_client, "admin", "admin123")
    qa_h = await _login_headers(test_client, "gia", "qa123")

    # 1. Simulate DLQ failure -> Retry -> Audit Log
    sim_dlq = await test_client.post("/api/monitoring/dlq/simulate-failure", headers=admin_h)
    assert sim_dlq.status_code == 200
    ev_id = sim_dlq.json()["event_id"]
    assert sim_dlq.json()["status"] == "failed_dlq"

    retry_res = await test_client.post(f"/api/monitoring/dlq/{ev_id}/retry", headers=admin_h)
    assert retry_res.status_code == 200
    assert retry_res.json()["status"] == "processed"

    # 2. Trigger 21:00 Daily P&L Telegram report
    tg = await test_client.post("/api/monitoring/telegram/send-daily-pnl?month=all", headers=admin_h)
    assert tg.status_code == 200
    assert tg.json()["alert_type"] == "daily_pnl_21h"

    # 3. OpenAI Daily Budget Guardrail: cap to $0.0001 -> AI reply MUST downgrade to pending_approval (Co-pilot)
    await test_client.patch("/api/settings", headers=admin_h, json={"daily_openai_budget_usd": 0.0001})
    sim_cap = await test_client.post(
        "/api/inbox/simulator/send",
        headers=qa_h,
        json={"customer_name": "Khách Test Budget", "channel": "web_simulator", "content": "Quần bò QJ003 còn hàng không shop?"},
    )
    assert sim_cap.status_code == 200
    assert sim_cap.json()["ai_message"]["draft_status"] == "pending_approval"
    assert "Budget Guardrail" in sim_cap.json()["hybrid_gate_reason"]

    # Restore budget to $5.00
    await test_client.patch("/api/settings", headers=admin_h, json={"daily_openai_budget_usd": 5.0})
    ov = (await test_client.get("/api/monitoring/overview", headers=admin_h)).json()
    assert ov["openai_budget"]["daily_budget_usd"] == 5.0
    assert len(ov["telegram_alerts"]) >= 2
