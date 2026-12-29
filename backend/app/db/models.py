from datetime import date, datetime
from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.db.database import Base


class Product(Base):
    __tablename__ = "products"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    sku_code: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(200), index=True)
    category: Mapped[str] = mapped_column(String(50), index=True)  # jeans, jogger, short, sip_nam, ao, kaki
    size_scale: Mapped[str] = mapped_column(String(20), default="letter")  # letter | numeric
    cost_price: Mapped[int] = mapped_column(Integer, default=100000)
    retail_price: Mapped[int] = mapped_column(Integer, default=299000)
    weight_kg: Mapped[float] = mapped_column(Float, default=0.3)
    default_policy_note: Mapped[str] = mapped_column(
        Text,
        default="Có vấn đề gọi shop, cho khách xem hàng thử hàng, Khách không lấy hàng thu 30k phí ship",
    )
    description: Mapped[str] = mapped_column(Text, default="")
    image_url: Mapped[str] = mapped_column(String(500), default="")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    variants: Mapped[list["ProductVariant"]] = relationship(back_populates="product", cascade="all, delete-orphan")
    combo_rules: Mapped[list["ComboPricingRule"]] = relationship(back_populates="product", cascade="all, delete-orphan")


class ProductVariant(Base):
    __tablename__ = "product_variants"
    __table_args__ = (UniqueConstraint("product_id", "color", "size", name="uq_product_color_size"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"), index=True)
    color: Mapped[str] = mapped_column(String(80), default="Mặc định")
    size: Mapped[str] = mapped_column(String(20))
    current_stock: Mapped[int] = mapped_column(Integer, default=0)
    reserved_stock: Mapped[int] = mapped_column(Integer, default=0)
    safety_stock_buffer: Mapped[int] = mapped_column(Integer, default=3)  # Đệm an toàn chống bán âm lên Shopee/TikTok
    low_stock_threshold: Mapped[int] = mapped_column(Integer, default=5)

    product: Mapped["Product"] = relationship(back_populates="variants")
    ledgers: Mapped[list["InventoryDailyLedger"]] = relationship(back_populates="variant", cascade="all, delete-orphan")


class ComboPricingRule(Base):
    __tablename__ = "combo_pricing_rules"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"), index=True)
    min_qty: Mapped[int] = mapped_column(Integer, default=2)
    bundle_total_price: Mapped[int] = mapped_column(Integer)
    is_freeship: Mapped[bool] = mapped_column(Boolean, default=True)
    label: Mapped[str] = mapped_column(String(120), default="Combo 2 sản phẩm")

    product: Mapped["Product"] = relationship(back_populates="combo_rules")


class SizeChart(Base):
    __tablename__ = "size_charts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    category: Mapped[str] = mapped_column(String(50), index=True)
    product_id: Mapped[int | None] = mapped_column(ForeignKey("products.id"), nullable=True)
    size_label: Mapped[str] = mapped_column(String(20))
    waist_size: Mapped[str] = mapped_column(String(20), default="")
    min_weight_kg: Mapped[float] = mapped_column(Float)
    max_weight_kg: Mapped[float] = mapped_column(Float)
    min_height_cm: Mapped[float] = mapped_column(Float, default=150)
    max_height_cm: Mapped[float] = mapped_column(Float, default=190)
    length_cm: Mapped[float | None] = mapped_column(Float, nullable=True)


class InventoryDailyLedger(Base):
    __tablename__ = "inventory_daily_ledger"
    __table_args__ = (UniqueConstraint("ledger_date", "variant_id", name="uq_ledger_date_variant"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ledger_date: Mapped[date] = mapped_column(Date, index=True)
    variant_id: Mapped[int] = mapped_column(ForeignKey("product_variants.id"), index=True)
    opening_qty: Mapped[int] = mapped_column(Integer, default=0)
    inbound_qty: Mapped[int] = mapped_column(Integer, default=0)
    outbound_qty: Mapped[int] = mapped_column(Integer, default=0)
    returned_qty: Mapped[int] = mapped_column(Integer, default=0)
    closing_qty: Mapped[int] = mapped_column(Integer, default=0)
    note: Mapped[str] = mapped_column(String(255), default="")

    variant: Mapped["ProductVariant"] = relationship(back_populates="ledgers")


class PurchaseOrder(Base):
    __tablename__ = "purchase_orders"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    po_code: Mapped[str] = mapped_column(String(64), unique=True)
    factory_name: Mapped[str] = mapped_column(String(200))
    product_id: Mapped[int | None] = mapped_column(ForeignKey("products.id"), nullable=True)
    order_date: Mapped[date] = mapped_column(Date)
    expected_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    unit_cost: Mapped[int] = mapped_column(Integer, default=130000)
    total_qty: Mapped[int] = mapped_column(Integer, default=0)
    deposit_amount: Mapped[int] = mapped_column(Integer, default=0)
    total_amount: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(32), default="deposited")  # ordered, deposited, received, cancelled
    size_breakdown_json: Mapped[dict] = mapped_column(JSON, default=dict)
    note: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class Staff(Base):
    __tablename__ = "staff"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    staff_code: Mapped[str] = mapped_column(String(50), unique=True, index=True)
    full_name: Mapped[str] = mapped_column(String(120))
    email: Mapped[str] = mapped_column(String(160), default="")
    password_hash: Mapped[str] = mapped_column(String(255), default="")
    role: Mapped[str] = mapped_column(String(32), default="qa_reviewer")  # admin, qa_reviewer, sale, warehouse
    hourly_rate: Mapped[int] = mapped_column(Integer, default=30000)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class FBAdMapping(Base):
    """Map Facebook Ad ID / Post ID -> Product SKU để AI tự biết khách đang hỏi mẫu nào từ quảng cáo."""
    __tablename__ = "fb_ad_mappings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ad_or_post_id: Mapped[str] = mapped_column(String(120), unique=True, index=True)
    title: Mapped[str] = mapped_column(String(220))
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"), index=True)
    campaign_name: Mapped[str] = mapped_column(String(180), default="")
    default_note: Mapped[str] = mapped_column(String(255), default="")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    product: Mapped["Product"] = relationship()


class Customer(Base):
    __tablename__ = "customers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    fb_psid: Mapped[str | None] = mapped_column(String(120), unique=True, nullable=True, index=True)
    full_name: Mapped[str] = mapped_column(String(160), index=True)
    phone: Mapped[str] = mapped_column(String(40), default="", index=True)
    default_address: Mapped[str] = mapped_column(Text, default="")
    province: Mapped[str] = mapped_column(String(80), default="")
    district: Mapped[str] = mapped_column(String(80), default="")
    ward: Mapped[str] = mapped_column(String(80), default="")
    height_cm: Mapped[int | None] = mapped_column(Integer, nullable=True)
    weight_kg: Mapped[int | None] = mapped_column(Integer, nullable=True)
    total_orders: Mapped[int] = mapped_column(Integer, default=0)
    returned_orders: Mapped[int] = mapped_column(Integer, default=0)
    risk_tag: Mapped[str] = mapped_column(String(32), default="normal")  # normal, vip, boom_risk
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class SalesChannel(Base):
    """Kênh bán hàng hợp nhất (v3): Đa Fanpage Facebook, Zalo OA, Shopee, TikTok Shop."""
    __tablename__ = "sales_channels"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    channel_code: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(160))
    platform: Mapped[str] = mapped_column(String(32), index=True)  # facebook | zalo_oa | shopee | tiktok_shop
    external_id: Mapped[str] = mapped_column(String(120), default="", index=True)  # FB page_id / Zalo OA ID / Shopee shop_id
    access_token: Mapped[str] = mapped_column(Text, default="")
    default_platform_fee_rate: Mapped[float] = mapped_column(Float, default=0.0)  # 0.0 cho FB/Zalo, ~0.105 Shopee, ~0.09 TikTok
    safety_stock_buffer: Mapped[int] = mapped_column(Integer, default=0)  # 0 cho FB/Zalo, 3-5 cho Shopee/TikTok
    round_robin_index: Mapped[int] = mapped_column(Integer, default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class ChannelStaffAssignment(Base):
    """Phân công nhân viên trực theo từng Fanpage/Kênh (phục vụ chia xoay vòng Round-Robin giống Pancake)."""
    __tablename__ = "channel_staff_assignments"
    __table_args__ = (UniqueConstraint("channel_id", "staff_id", name="uq_channel_staff"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    channel_id: Mapped[int] = mapped_column(ForeignKey("sales_channels.id"), index=True)
    staff_id: Mapped[int] = mapped_column(ForeignKey("staff.id"), index=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class WebhookEvent(Base):
    """Hàng đợi Webhook bền vững (Idempotency chống trùng lặp + Dead-Letter Queue có nút Retry trên Web)."""
    __tablename__ = "webhook_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    event_uid: Mapped[str] = mapped_column(String(160), unique=True, index=True)
    source: Mapped[str] = mapped_column(String(32), index=True)  # facebook | zalo_oa | shopee | tiktok_shop | ghtk
    channel_id: Mapped[int | None] = mapped_column(ForeignKey("sales_channels.id"), nullable=True, index=True)
    payload_json: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(24), default="queued", index=True)  # queued | processing | processed | failed_dlq
    retry_count: Mapped[int] = mapped_column(Integer, default=0)
    last_error: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)
    processed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class LLMUsageLog(Base):
    """Theo dõi mức tiêu thụ Token & chi phí USD OpenAI theo ngày để kiểm soát ngân sách (tránh cháy ví)."""
    __tablename__ = "llm_usage_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    agent_name: Mapped[str] = mapped_column(String(40), index=True)
    provider: Mapped[str] = mapped_column(String(40))
    model: Mapped[str] = mapped_column(String(80))
    prompt_tokens: Mapped[int] = mapped_column(Integer, default=0)
    completion_tokens: Mapped[int] = mapped_column(Integer, default=0)
    total_tokens: Mapped[int] = mapped_column(Integer, default=0)
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0)
    conversation_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)


class TelegramAlertLog(Base):
    """Lịch sử cảnh báo Telegram & báo cáo tổng kết 21:00 hàng tối."""
    __tablename__ = "telegram_alert_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    alert_type: Mapped[str] = mapped_column(String(40), index=True)  # webhook_dlq | low_stock | ghtk_delay | openai_budget | daily_pnl_21h
    severity: Mapped[str] = mapped_column(String(20), default="info")  # info | warning | critical
    title: Mapped[str] = mapped_column(String(200))
    message: Mapped[str] = mapped_column(Text)
    delivered: Mapped[bool] = mapped_column(Boolean, default=True)
    delivery_mode: Mapped[str] = mapped_column(String(32), default="demo_logged")  # telegram_live | demo_logged
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)


class SystemAuditLog(Base):
    """Nhật ký Audit Log toàn hệ thống: ai sửa giá, nhập/xuất kho, hủy đơn, đổi cấu hình, quản trị nhân viên."""
    __tablename__ = "system_audit_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    actor_staff_id: Mapped[int | None] = mapped_column(ForeignKey("staff.id"), nullable=True, index=True)
    actor_code: Mapped[str] = mapped_column(String(50), default="system", index=True)
    action: Mapped[str] = mapped_column(String(64), index=True)
    entity_type: Mapped[str] = mapped_column(String(64), default="")
    entity_id: Mapped[str] = mapped_column(String(80), default="")
    details_json: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)


class Conversation(Base):
    __tablename__ = "conversations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"), index=True)
    sales_channel_id: Mapped[int | None] = mapped_column(ForeignKey("sales_channels.id"), nullable=True, index=True)
    channel: Mapped[str] = mapped_column(String(32), default="web_simulator")  # fb_messenger, fb_comment, zalo_oa, shopee, tiktok_shop, web_simulator
    fb_thread_id: Mapped[str | None] = mapped_column(String(120), nullable=True, index=True)
    fb_ad_id: Mapped[str] = mapped_column(String(120), default="", index=True)
    matched_product_id: Mapped[int | None] = mapped_column(ForeignKey("products.id"), nullable=True)
    post_title: Mapped[str] = mapped_column(String(255), default="")
    assigned_staff_id: Mapped[int | None] = mapped_column(ForeignKey("staff.id"), nullable=True)
    ai_mode: Mapped[str] = mapped_column(String(32), default="hybrid")  # hybrid, auto_pilot, co_pilot, paused_by_human
    paused_until: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    tags_json: Mapped[list] = mapped_column(JSON, default=list)
    status: Mapped[str] = mapped_column(String(32), default="open")  # open, pending_qa, handed_off, resolved
    unread_count: Mapped[int] = mapped_column(Integer, default=0)
    last_message_preview: Mapped[str] = mapped_column(String(300), default="")
    last_message_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    customer: Mapped["Customer"] = relationship()
    sales_channel: Mapped["SalesChannel | None"] = relationship()
    assigned_staff: Mapped["Staff | None"] = relationship()
    messages: Mapped[list["Message"]] = relationship(back_populates="conversation", cascade="all, delete-orphan")


class Message(Base):
    __tablename__ = "messages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    conversation_id: Mapped[int] = mapped_column(ForeignKey("conversations.id"), index=True)
    sender_type: Mapped[str] = mapped_column(String(32))  # customer, ai_sales, ai_logistics, staff, system
    staff_id: Mapped[int | None] = mapped_column(ForeignKey("staff.id"), nullable=True)
    content: Mapped[str] = mapped_column(Text)
    attachments_json: Mapped[list] = mapped_column(JSON, default=list)
    ai_confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    tool_calls_json: Mapped[list] = mapped_column(JSON, default=list)
    draft_status: Mapped[str] = mapped_column(String(32), default="sent")  # sent, pending_approval, edited_and_sent, rejected
    needs_qa: Mapped[bool] = mapped_column(Boolean, default=False)
    is_hidden_comment: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)

    conversation: Mapped["Conversation"] = relationship(back_populates="messages")
    qa_review: Mapped["AIQAReview | None"] = relationship(back_populates="message", uselist=False)


class AIQAReview(Base):
    __tablename__ = "ai_qa_reviews"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    message_id: Mapped[int] = mapped_column(ForeignKey("messages.id"), unique=True, index=True)
    reviewer_staff_id: Mapped[int] = mapped_column(ForeignKey("staff.id"), index=True)
    verdict: Mapped[str] = mapped_column(String(32))  # accurate, minor_edit, critical_error
    error_category: Mapped[str] = mapped_column(String(40), default="none")  # none, wrong_price, wrong_stock, wrong_size, tone, hallucination
    corrected_reply: Mapped[str | None] = mapped_column(Text, nullable=True)
    added_to_kb: Mapped[bool] = mapped_column(Boolean, default=False)
    notes: Mapped[str] = mapped_column(Text, default="")
    reviewed_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)
    # Admin cross-check Audit chống QA bấm ẩu
    audit_status: Mapped[str] = mapped_column(String(24), default="pending", index=True)  # pending, passed, missed_error
    audit_penalty_vnd: Mapped[int] = mapped_column(Integer, default=0)
    audited_by_id: Mapped[int | None] = mapped_column(ForeignKey("staff.id"), nullable=True)
    audit_note: Mapped[str] = mapped_column(Text, default="")
    audited_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    message: Mapped["Message"] = relationship(back_populates="qa_review")


class KnowledgeArticle(Base):
    __tablename__ = "knowledge_articles"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    title: Mapped[str] = mapped_column(String(200))
    category: Mapped[str] = mapped_column(String(40), default="policy")  # policy, size_guide, faq, qa_learned
    keywords: Mapped[str] = mapped_column(String(300), default="")
    content: Mapped[str] = mapped_column(Text)
    source_qa_review_id: Mapped[int | None] = mapped_column(ForeignKey("ai_qa_reviews.id"), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class Order(Base):
    __tablename__ = "orders"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    order_code: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    order_date: Mapped[date] = mapped_column(Date, index=True)
    sales_channel_id: Mapped[int | None] = mapped_column(ForeignKey("sales_channels.id"), nullable=True, index=True)
    customer_id: Mapped[int | None] = mapped_column(ForeignKey("customers.id"), nullable=True, index=True)
    conversation_id: Mapped[int | None] = mapped_column(ForeignKey("conversations.id"), nullable=True, index=True)
    staff_id: Mapped[int | None] = mapped_column(ForeignKey("staff.id"), nullable=True, index=True)
    staff_code_raw: Mapped[str] = mapped_column(String(40), default="AI")
    source: Mapped[str] = mapped_column(String(32), default="ai_bot")  # ai_bot, staff_manual, hybrid, imported_sheet
    order_type: Mapped[str] = mapped_column(String(32), default="normal")  # normal, exchange
    carrier: Mapped[str] = mapped_column(String(32), default="ghtk")  # ghtk, ghn, vnpost, other
    external_tracking_code: Mapped[str] = mapped_column(String(80), default="")
    stock_reserved: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(String(32), default="draft", index=True)
    # draft, confirmed, sent_ghtk, delivering, delivered, delayed, returning, returned, cancelled
    total_qty: Mapped[int] = mapped_column(Integer, default=1)
    weight_kg: Mapped[float] = mapped_column(Float, default=0.3)
    goods_value: Mapped[int] = mapped_column(Integer, default=359000)
    cod_amount: Mapped[int] = mapped_column(Integer, default=359000)
    total_cost_price: Mapped[int] = mapped_column(Integer, default=143000)
    estimated_ship_fee: Mapped[int] = mapped_column(Integer, default=30000)
    actual_ship_fee: Mapped[int | None] = mapped_column(Integer, nullable=True)
    platform_fee_vnd: Mapped[int] = mapped_column(Integer, default=0)  # Phí sàn Shopee/TikTok + Freeship Xtra + Affiliate
    recipient_name: Mapped[str] = mapped_column(String(160), default="")
    recipient_phone: Mapped[str] = mapped_column(String(40), default="", index=True)
    recipient_address: Mapped[str] = mapped_column(Text, default="")
    province: Mapped[str] = mapped_column(String(80), default="")
    district: Mapped[str] = mapped_column(String(80), default="")
    ward: Mapped[str] = mapped_column(String(80), default="")
    note: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    sales_channel: Mapped["SalesChannel | None"] = relationship()
    items: Mapped[list["OrderItem"]] = relationship(back_populates="order", cascade="all, delete-orphan")
    shipment: Mapped["GHTKShipment | None"] = relationship(back_populates="order", uselist=False, cascade="all, delete-orphan")


class OrderItem(Base):
    __tablename__ = "order_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"), index=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"), index=True)
    variant_id: Mapped[int | None] = mapped_column(ForeignKey("product_variants.id"), nullable=True)
    sku_name_raw: Mapped[str] = mapped_column(String(255), default="")
    color: Mapped[str] = mapped_column(String(80), default="Mặc định")
    size: Mapped[str] = mapped_column(String(20), default="30")
    qty: Mapped[int] = mapped_column(Integer, default=1)
    unit_cost: Mapped[int] = mapped_column(Integer, default=100000)
    unit_price: Mapped[int] = mapped_column(Integer, default=300000)

    order: Mapped["Order"] = relationship(back_populates="items")
    product: Mapped["Product"] = relationship()


class GHTKShipment(Base):
    __tablename__ = "ghtk_shipments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"), unique=True, index=True)
    ghtk_label: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    partner_id: Mapped[str] = mapped_column(String(80), index=True)
    status_id: Mapped[int] = mapped_column(Integer, default=2, index=True)
    status_text: Mapped[str] = mapped_column(String(120), default="Đã tiếp nhận")
    ship_fee: Mapped[int] = mapped_column(Integer, default=30000)
    cod_amount: Mapped[int] = mapped_column(Integer, default=0)
    cod_reconciled: Mapped[bool] = mapped_column(Boolean, default=False)
    delay_reason: Mapped[str] = mapped_column(String(255), default="")
    estimated_deliver_time: Mapped[str] = mapped_column(String(80), default="2-3 ngày")
    is_mock: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    order: Mapped["Order"] = relationship(back_populates="shipment")
    webhook_logs: Mapped[list["GHTKWebhookLog"]] = relationship(back_populates="shipment", cascade="all, delete-orphan")


class GHTKWebhookLog(Base):
    __tablename__ = "ghtk_webhook_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    shipment_id: Mapped[int] = mapped_column(ForeignKey("ghtk_shipments.id"), index=True)
    status_id: Mapped[int] = mapped_column(Integer)
    reason_code: Mapped[str] = mapped_column(String(40), default="")
    reason: Mapped[str] = mapped_column(String(255), default="")
    raw_payload_json: Mapped[dict] = mapped_column(JSON, default=dict)
    received_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    shipment: Mapped["GHTKShipment"] = relationship(back_populates="webhook_logs")


class DailyAdSpend(Base):
    __tablename__ = "daily_ad_spends"
    __table_args__ = (UniqueConstraint("spend_date", "product_id", name="uq_spend_date_product"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    spend_date: Mapped[date] = mapped_column(Date, index=True)
    product_id: Mapped[int | None] = mapped_column(ForeignKey("products.id"), nullable=True, index=True)
    ads_cost_vnd: Mapped[int] = mapped_column(Integer, default=0)
    note: Mapped[str] = mapped_column(String(200), default="")


class ShiftLog(Base):
    __tablename__ = "shift_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    staff_id: Mapped[int] = mapped_column(ForeignKey("staff.id"), index=True)
    work_date: Mapped[date] = mapped_column(Date, index=True)
    slot_label: Mapped[str] = mapped_column(String(32))  # 06:00-07:00 ...
    hours: Mapped[float] = mapped_column(Float, default=1.0)
    day_type: Mapped[str] = mapped_column(String(32), default="normal")  # normal, weekend, holiday_tet
    multiplier: Mapped[float] = mapped_column(Float, default=1.0)
    note: Mapped[str] = mapped_column(String(255), default="")


class SystemConfig(Base):
    __tablename__ = "system_configs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    default_hourly_rate: Mapped[int] = mapped_column(Integer, default=30000)
    weekend_multiplier: Mapped[float] = mapped_column(Float, default=1.5)
    holiday_tet_multiplier: Mapped[float] = mapped_column(Float, default=3.0)
    qa_review_bonus: Mapped[int] = mapped_column(Integer, default=500)
    critical_bug_bonus: Mapped[int] = mapped_column(Integer, default=2000)
    audit_penalty_amount: Mapped[int] = mapped_column(Integer, default=5000)
    manual_order_commission: Mapped[int] = mapped_column(Integer, default=3000)
    estimated_return_rate: Mapped[float] = mapped_column(Float, default=0.20)
    default_ship_fee: Mapped[int] = mapped_column(Integer, default=30000)
    auto_hide_phone_comment: Mapped[bool] = mapped_column(Boolean, default=True)
    auto_inbox_comment: Mapped[bool] = mapped_column(Boolean, default=True)
    debounce_seconds: Mapped[int] = mapped_column(Integer, default=3)
    default_ai_mode: Mapped[str] = mapped_column(String(32), default="hybrid")
    hybrid_unlock_accuracy: Mapped[float] = mapped_column(Float, default=92.0)
    llm_provider: Mapped[str] = mapped_column(String(32), default="openai")
    llm_model: Mapped[str] = mapped_column(String(64), default="gpt-4o-mini")
    google_sheet_sync_folder_id: Mapped[str] = mapped_column(String(160), default="")
    daily_openai_budget_usd: Mapped[float] = mapped_column(Float, default=5.0)
    default_marketplace_safety_stock: Mapped[int] = mapped_column(Integer, default=3)
    telegram_bot_token: Mapped[str] = mapped_column(String(200), default="")
    telegram_chat_id: Mapped[str] = mapped_column(String(100), default="")
    telegram_daily_report_hour: Mapped[int] = mapped_column(Integer, default=21)
    demo_mode: Mapped[bool] = mapped_column(Boolean, default=True)


class QuickReplyTemplate(Base):
    __tablename__ = "quick_reply_templates"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    shortcut: Mapped[str] = mapped_column(String(32), unique=True)
    title: Mapped[str] = mapped_column(String(120))
    content: Mapped[str] = mapped_column(Text)
    category: Mapped[str] = mapped_column(String(40), default="sales")
