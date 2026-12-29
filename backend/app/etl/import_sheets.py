from __future__ import annotations

import hashlib
import re
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import openpyxl
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.db.models import (
    AIQAReview,
    ChannelStaffAssignment,
    ComboPricingRule,
    Conversation,
    Customer,
    DailyAdSpend,
    FBAdMapping,
    GHTKShipment,
    InventoryDailyLedger,
    KnowledgeArticle,
    LLMUsageLog,
    Message,
    Order,
    OrderItem,
    Product,
    ProductVariant,
    PurchaseOrder,
    QuickReplyTemplate,
    SalesChannel,
    ShiftLog,
    SizeChart,
    Staff,
    SystemAuditLog,
    SystemConfig,
    TelegramAlertLog,
    WebhookEvent,
)
from app.integrations.facebook import mask_phone
from app.integrations.ghtk import GHTK_STATUS_MAP, map_ghtk_to_order_status
from app.services.auth_service import hash_password


VN_PROVINCES = [
    ("Hà Nội", ["hà nội", "ha noi", " hn", "hnoi", "đông anh", "bắc từ liêm", "cầu giấy", "mỹ đức", "bđ hn"]),
    ("Hồ Chí Minh", ["hồ chí minh", "ho chi minh", "hcm", "tphcm", "sài gòn", "quận 12", "quận 10", "tân phú"]),
    ("Đà Nẵng", ["đà nẵng", "da nang", "cẩm lệ"]),
    ("Hải Phòng", ["hải phòng", "hai phong", "an dương", "ngô quyền", "đồ sơn"]),
    ("Đồng Nai", ["đồng nai", "dong nai", "nhơn trạch", "cẩm mỹ", "biên hòa"]),
    ("Bình Dương", ["bình dương", "binh duong", "thủ dầu một"]),
    ("Bà Rịa - Vũng Tàu", ["brvt", "vũng tàu", "châu đức", "phú mỹ"]),
    ("Đắk Lắk", ["đắk lắk", "daklak", "đăk lak", "buôn mê", "buôn hồ"]),
    ("Nghệ An", ["nghệ an", "nghe an", "nge an", "nam đàn"]),
    ("Kiên Giang", ["kiên giang", "kiêng giang", "phú quốc"]),
    ("Nam Định", ["nam định", "nam dinh", "ý yên"]),
    ("Ninh Bình", ["ninh bình", "ninh binh", "nho quan"]),
    ("Vĩnh Phúc", ["vĩnh phúc", "vinh phuc", "bình xuyên", "vĩnh yên"]),
    ("Đồng Tháp", ["đồng tháp", "dong thap", "cao lãnh"]),
    ("Hà Nam", ["hà nam", "ha nam", "duy tiên", "lý nhân"]),
    ("Bắc Ninh", ["bắc ninh", "bac ninh", "từ sơn"]),
    ("Quảng Nam", ["quảng nam", "quang nam", "quế sơn"]),
    ("Tiền Giang", ["tiền giang", "tien giang", "mỹ tho"]),
    ("Gia Lai", ["gia lai", "phú thiện"]),
    ("Khánh Hòa", ["khánh hòa", "khanh hoa", "ninh hòa"]),
    ("Quảng Ngãi", ["quảng ngãi", "quang ngai", "bình sơn"]),
    ("Cao Bằng", ["cao bằng", "cao bang"]),
    ("Thái Nguyên", ["thái nguyên", "thai nguyen"]),
    ("An Giang", ["an giang", "chợ mới", "cho mới"]),
    ("Lào Cai", ["lào cai", "lao cai"]),
    ("Hải Dương", ["hải dương", "hai duong", "hai duoing"]),
    ("Thanh Hóa", ["thanh hóa", "thanh hoa"]),
    ("Cần Thơ", ["cần thơ", "can tho"]),
]

# Giá vốn & giá lẻ tham chiếu trực tiếp từ sheet `dtdk` của THÁNG 5
SHEET_PRICING_MAP: dict[str, tuple[int, int, int, str]] = {
    # key_norm: (cost_price, retail_price, combo2_price, category)
    "qj003": (143000, 359000, 600000, "jeans"),
    "qj002_nu": (115000, 329000, 580000, "jeans"),
    "qj002_nam": (130000, 349000, 600000, "jeans"),
    "qj001": (140000, 359000, 600000, "jeans"),
    "qj004": (145000, 359000, 600000, "jeans"),
    "qj005": (135000, 349000, 590000, "jeans"),
    "bo_003": (115000, 329000, 560000, "jeans"),
    "bo_005": (115000, 279000, 500000, "jeans"),
    "bo_001": (120000, 299000, 540000, "jeans"),
    "bo_khoa_2": (130000, 349000, 600000, "jeans"),
    "bo_khoa_1": (125000, 329000, 580000, "jeans"),
    "bo_2": (120000, 319000, 560000, "jeans"),
    "short_chu": (55000, 149000, 260000, "short"),
    "short_1": (52000, 139000, 240000, "short"),
    "short_7": (50000, 129000, 230000, "short"),
    "jg_3": (65000, 199000, 350000, "jogger"),
    "jg_4": (70000, 209000, 360000, "jogger"),
    "jg_1": (65000, 199000, 350000, "jogger"),
    "jg_5": (70000, 209000, 360000, "jogger"),
    "kaki": (95000, 259000, 460000, "kaki"),
    "ao_co_tau": (85000, 229000, 399000, "ao"),
    "ao_jacket": (160000, 399000, 720000, "ao"),
    "sip_nam": (28000, 99000, 179000, "sip_nam"),
}


def slugify_sku(raw: str) -> str:
    s = (raw or "").strip().upper()
    replacements = {
        "À": "A", "Á": "A", "Ạ": "A", "Ả": "A", "Ã": "A", "Â": "A", "Ầ": "A", "Ấ": "A", "Ậ": "A", "Ẩ": "A", "Ẫ": "A",
        "Ă": "A", "Ằ": "A", "Ắ": "A", "Ặ": "A", "Ẳ": "A", "Ẵ": "A",
        "È": "E", "É": "E", "Ẹ": "E", "Ẻ": "E", "Ẽ": "E", "Ê": "E", "Ề": "E", "Ế": "E", "Ệ": "E", "Ể": "E", "Ễ": "E",
        "Ì": "I", "Í": "I", "Ị": "I", "Ỉ": "I", "Ĩ": "I",
        "Ò": "O", "Ó": "O", "Ọ": "O", "Ỏ": "O", "Õ": "O", "Ô": "O", "Ồ": "O", "Ố": "O", "Ộ": "O", "Ổ": "O", "Ỗ": "O",
        "Ơ": "O", "Ờ": "O", "Ớ": "O", "Ợ": "O", "Ở": "O", "Ỡ": "O",
        "Ù": "U", "Ú": "U", "Ụ": "U", "Ủ": "U", "Ũ": "U", "Ư": "U", "Ừ": "U", "Ứ": "U", "Ự": "U", "Ử": "U", "Ữ": "U",
        "Ỳ": "Y", "Ý": "Y", "Ỵ": "Y", "Ỷ": "Y", "Ỹ": "Y",
        "Đ": "D",
    }
    for k, v in replacements.items():
        s = s.replace(k, v)
    s = re.sub(r"[^A-Z0-9]+", "_", s).strip("_")
    return s[:50] or "SKU_UNKNOWN"


def infer_pricing_and_category(name: str) -> tuple[int, int, int, str, str]:
    """Return (cost_price, retail_price, combo2_price, category, size_scale)."""
    sl = slugify_sku(name).lower()
    if any(k in sl for k in ["sip", "gucci", "guci", "hoang_gia", "lambo", "versace", "icon", "add_", "adidas", "ny_mlb", "nba"]):
        c, r, cb, cat = SHEET_PRICING_MAP["sip_nam"]
        return c, r, cb, cat, "letter"
    if "qj003" in sl or "qj_003" in sl or "qj03" in sl:
        c, r, cb, cat = SHEET_PRICING_MAP["qj003"]
        return c, r, cb, cat, "numeric"
    if ("qj002" in sl or "qj02" in sl) and "nu" in sl:
        c, r, cb, cat = SHEET_PRICING_MAP["qj002_nu"]
        return c, r, cb, cat, "numeric"
    if ("qj002" in sl or "qj02" in sl) and "nam" in sl:
        c, r, cb, cat = SHEET_PRICING_MAP["qj002_nam"]
        return c, r, cb, cat, "numeric"
    if "qj001" in sl or "qj_001" in sl or "qj01" in sl:
        c, r, cb, cat = SHEET_PRICING_MAP["qj001"]
        return c, r, cb, cat, "numeric"
    if "qj004" in sl or "qj_004" in sl or "qj_04" in sl or "qj04" in sl:
        c, r, cb, cat = SHEET_PRICING_MAP["qj004"]
        return c, r, cb, cat, "numeric"
    if "qj005" in sl or "qj05" in sl:
        c, r, cb, cat = SHEET_PRICING_MAP["qj005"]
        return c, r, cb, cat, "numeric"
    if "bo_khoa_2" in sl:
        c, r, cb, cat = SHEET_PRICING_MAP["bo_khoa_2"]
        return c, r, cb, cat, "numeric"
    if "bo_khoa_1" in sl:
        c, r, cb, cat = SHEET_PRICING_MAP["bo_khoa_1"]
        return c, r, cb, cat, "numeric"
    if "bo_003" in sl or "bo_03" in sl or "bo_3" in sl:
        c, r, cb, cat = SHEET_PRICING_MAP["bo_003"]
        return c, r, cb, cat, "numeric"
    if "bo_005" in sl or "bo_5" in sl:
        c, r, cb, cat = SHEET_PRICING_MAP["bo_005"]
        return c, r, cb, cat, "numeric"
    if "bo_001" in sl or "bo_01" in sl:
        c, r, cb, cat = SHEET_PRICING_MAP["bo_001"]
        return c, r, cb, cat, "numeric"
    if "bo_2" in sl:
        c, r, cb, cat = SHEET_PRICING_MAP["bo_2"]
        return c, r, cb, cat, "numeric"
    if "short_chu" in sl or "short_in" in sl:
        c, r, cb, cat = SHEET_PRICING_MAP["short_chu"]
        return c, r, cb, cat, "letter"
    if "short_1" in sl:
        c, r, cb, cat = SHEET_PRICING_MAP["short_1"]
        return c, r, cb, cat, "letter"
    if "short_7" in sl or "short_07" in sl:
        c, r, cb, cat = SHEET_PRICING_MAP["short_7"]
        return c, r, cb, cat, "letter"
    if "jg" in sl or "jogger" in sl:
        c, r, cb, cat = SHEET_PRICING_MAP["jg_3"]
        return c, r, cb, cat, "letter"
    if "kaki" in sl:
        c, r, cb, cat = SHEET_PRICING_MAP["kaki"]
        return c, r, cb, cat, "letter"
    if "co_tau" in sl:
        c, r, cb, cat = SHEET_PRICING_MAP["ao_co_tau"]
        return c, r, cb, cat, "letter"
    if "jacket" in sl or "khoac" in sl:
        c, r, cb, cat = SHEET_PRICING_MAP["ao_jacket"]
        return c, r, cb, cat, "letter"
    if sl.startswith("q"):
        return 130000, 339000, 580000, "jeans", "numeric"
    return 110000, 299000, 520000, "jeans", "letter"


def extract_province(address: str) -> str:
    low = f" {(address or '').lower()} "
    for prov, kws in VN_PROVINCES:
        if any(k in low for k in kws):
            return prov
    return "Hà Nội"


def safe_int(val: Any, default: int = 0) -> int:
    if val is None:
        return default
    if isinstance(val, (int, float)):
        return int(round(val))
    s = str(val).strip()
    if not s or s.startswith("#"):
        return default
    digits = re.sub(r"[^\d\-]", "", s)
    try:
        return int(digits) if digits else default
    except ValueError:
        return default


def safe_float(val: Any, default: float = 0.3) -> float:
    if val is None:
        return default
    if isinstance(val, (int, float)):
        return float(val)
    try:
        return float(str(val).replace(",", ".").strip())
    except ValueError:
        return default


def parse_excel_date(val: Any, fallback: date) -> date:
    if isinstance(val, datetime):
        return val.date()
    if isinstance(val, date):
        return val
    s = str(val or "").strip()
    for fmt in ("%d/%m/%Y", "%d-%m-%Y", "%Y-%m-%d", "%d/%m/%y"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return fallback


async def seed_defaults(session: AsyncSession) -> None:
    cfg = (await session.execute(select(SystemConfig))).scalar_one_or_none()
    if not cfg:
        session.add(SystemConfig(demo_mode=settings.demo_mode))

    # Staff list from sheet `dtdk` Bảng 2 (seeded with hashed passwords for Pilot v2 JWT RBAC)
    default_staff = [
        ("admin", "Quản trị Shop (Chủ shop)", "admin", 45000, "admin123"),
        ("gia", "Gia (QA Lead & Sale)", "qa_reviewer", 35000, "qa123"),
        ("phuong", "Phượng (QA & Sale)", "qa_reviewer", 30000, "qa123"),
        ("bich", "Bích (QA & Sale)", "qa_reviewer", 30000, "qa123"),
        ("khanh", "Khánh (QA & Kho)", "qa_reviewer", 30000, "qa123"),
        ("huyen", "Huyền (QA & CSKH)", "qa_reviewer", 30000, "qa123"),
        ("chung", "Chung (Sale)", "sale", 30000, "qa123"),
        ("hang", "Hằng (Kho vận GHTK)", "warehouse", 30000, "kho123"),
    ]
    existing_staff = {s.staff_code: s for s in (await session.execute(select(Staff))).scalars().all()}
    for code, name, role, rate, raw_pw in default_staff:
        if code not in existing_staff:
            session.add(
                Staff(
                    staff_code=code,
                    full_name=name,
                    role=role,
                    hourly_rate=rate,
                    password_hash=hash_password(raw_pw),
                )
            )
        elif not existing_staff[code].password_hash:
            existing_staff[code].password_hash = hash_password(raw_pw)

    # Size charts (real jeans chart from `THÁNG 5` sheet `dtdk` rows 67-73 + sip_nam + ao/jogger)
    if (await session.execute(select(func.count(SizeChart.id)))).scalar_one() == 0:
        charts = [
            # Quần bò (real data from dtdk!)
            ("jeans", "S", "28", 40, 48, 155, 165, 91),
            ("jeans", "M", "29", 45, 55, 158, 168, 93),
            ("jeans", "L", "30", 55, 67, 162, 173, 95),
            ("jeans", "XL", "31", 65, 75, 165, 178, 97),
            ("jeans", "2XL", "32", 73, 85, 168, 182, 100),
            ("jeans", "3XL", "34", 85, 95, 170, 186, 103),
            ("jeans", "4XL", "36", 95, 105, 172, 190, 103),
            # Sịp nam
            ("sip_nam", "L", "", 48, 58, 155, 170, None),
            ("sip_nam", "XL", "", 58, 68, 160, 175, None),
            ("sip_nam", "2XL", "", 68, 78, 165, 180, None),
            ("sip_nam", "3XL", "", 78, 88, 168, 185, None),
            ("sip_nam", "4XL", "", 88, 100, 170, 190, None),
            # Jogger / Short / Kaki / Áo
            ("jogger", "M", "29", 45, 55, 155, 168, 92),
            ("jogger", "L", "30", 55, 65, 160, 174, 94),
            ("jogger", "XL", "31", 65, 75, 165, 178, 96),
            ("jogger", "2XL", "32", 75, 85, 168, 182, 98),
            ("jogger", "3XL", "34", 85, 95, 170, 188, 100),
            ("short", "M", "29", 45, 56, 155, 168, 48),
            ("short", "L", "30", 56, 66, 160, 175, 50),
            ("short", "XL", "31", 66, 76, 165, 180, 52),
            ("short", "2XL", "32", 76, 86, 168, 185, 54),
            ("ao", "S", "", 45, 55, 155, 165, None),
            ("ao", "M", "", 55, 63, 160, 170, None),
            ("ao", "L", "", 63, 72, 165, 176, None),
            ("ao", "XL", "", 72, 82, 170, 182, None),
            ("ao", "2XL", "", 82, 92, 172, 188, None),
        ]
        for cat, sl, ws, min_w, max_w, min_h, max_h, length in charts:
            session.add(
                SizeChart(
                    category=cat,
                    size_label=sl,
                    waist_size=ws,
                    min_weight_kg=min_w,
                    max_weight_kg=max_w,
                    min_height_cm=min_h,
                    max_height_cm=max_h,
                    length_cm=length,
                )
            )

    # Quick replies (Pancake-style shortcuts)
    if (await session.execute(select(func.count(QuickReplyTemplate.id)))).scalar_one() == 0:
        templates = [
            ("/gia", "Báo giá combo Quần Bò", "Dạ mẫu quần bò bên shop giá lẻ 359k/quần, đặc biệt mua Combo 2 quần chỉ còn 600k + miễn phí ship toàn quốc ạ! Anh/chị lấy 2 màu cho lợi nha ❤️", "sales"),
            ("/size", "Hỏi chiều cao cân nặng", "Dạ anh/chị cho shop xin chiều cao và cân nặng để shop tư vấn chuẩn size vừa đẹp nhất ạ (shop có đủ size từ 45kg đến 100kg)!", "sales"),
            ("/ship", "Chính sách xem hàng & ship", "Dạ shop giao hàng qua GHTK toàn quốc (2-4 ngày). Anh/chị được kiểm tra hàng và thử hàng thoải mái trước khi thanh toán; nếu không vừa ý gửi lại shipper giúp shop 30k phí ship ạ.", "policy"),
            ("/doi", "Hướng dẫn đổi size", "Dạ shop hỗ trợ đổi size trong vòng 7 ngày kể từ khi nhận hàng. Shop tạo đơn đổi GHTK giao quần mới tận nơi và thu lại quần cũ, phụ phí ship đổi chỉ 30k ạ!", "policy"),
            ("/chot", "Xác nhận thông tin chốt đơn", "Dạ anh/chị cho shop xin: Họ tên + SĐT + Địa chỉ cụ thể để shop lên đơn gửi GHTK ngay hôm nay ạ!", "sales"),
        ]
        for sc, title, content, cat in templates:
            session.add(QuickReplyTemplate(shortcut=sc, title=title, content=content, category=cat))

    # Knowledge Base (RAG)
    if (await session.execute(select(func.count(KnowledgeArticle.id)))).scalar_one() == 0:
        articles = [
            (
                "Chính sách kiểm hàng, thử hàng & hoàn hàng",
                "policy",
                "kiem hang,thu hang,ship,hoan,30k,khong lay",
                "Khách hàng được kiểm tra hàng và thử hàng thoải mái trước khi thanh toán. Nếu khách không lấy hàng vui lòng thanh toán 30.000đ phí ship cho shipper GHTK. Mọi vấn đề phát sinh khi nhận hàng vui lòng gọi hotline shop.",
            ),
            (
                "Chính sách đổi size / đổi mẫu",
                "policy",
                "doi size,doi hang,doi mau,chat,rong,30k",
                "Shop hỗ trợ đổi size/đổi mẫu trong 7 ngày với sản phẩm còn nguyên tem mác. Shop tạo đơn đổi GHTK giao hàng mới và thu lại hàng cũ tận nơi, tiền thu hộ (COD) đơn đổi là 30.000đ phí vận chuyển (cộng chênh lệch nếu đổi sang mẫu giá cao hơn).",
            ),
            (
                "Ưu đãi Combo mua 2 sản phẩm",
                "faq",
                "combo,giam gia,khuyen mai,freeship,2 quan,2 cai",
                "Khi mua từ 2 quần bò/jeans trở lên khách được áp giá Combo siêu tiết kiệm (ví dụ QJ003 Thêu lẻ 359k/cái, mua 2 cái chỉ 600k — tiết kiệm 118k) và được miễn phí vận chuyển toàn quốc.",
            ),
            (
                "Thời gian giao hàng GHTK",
                "faq",
                "bao lau,giao hang,ghtk,van chuyen,ship",
                "Shop giao hàng qua Giao Hàng Tiết Kiệm (GHTK). Nội thành Hà Nội nhận sau 1-2 ngày (phí ~22k), các tỉnh miền Bắc 2-3 ngày, miền Trung/Nam 3-4 ngày (phí 30k-35k, freeship đơn combo).",
            ),
            (
                "Hướng dẫn chọn size Quần Bò nam nữ",
                "size_guide",
                "size,can nang,chieu cao,quan bo,jeans,bang size",
                "Bảng size chuẩn quần bò shop: Size 28/S (40-48kg), Size 29/M (45-55kg, dài 93cm), Size 30/L (55-67kg, dài 95cm), Size 31/XL (65-75kg, dài 97cm), Size 32/2XL (73-85kg, dài 100cm), Size 34/3XL (85-95kg, dài 103cm), Size 36/4XL (95-105kg, dài 103cm). Nếu thích mặc thoải mái hoặc bụng to nên tăng 1 size.",
            ),
        ]
        for title, cat, kws, content in articles:
            session.add(KnowledgeArticle(title=title, category=cat, keywords=kws, content=content))

    await session.flush()

    # v3 Omnichannel Sales Channels (Multi-FB Pages, Zalo OA, Shopee, TikTok Shop) + Round-Robin Staff Assignments
    if (await session.execute(select(func.count(SalesChannel.id)))).scalar_one() == 0:
        channels_seed = [
            ("FB_PAGE_CHINH", "Fanpage Thời Trang Nam Chính", "facebook", "fb_page_100001", 0.0, 0),
            ("FB_PAGE_SALE", "Fanpage Xả Kho & Combo 600k", "facebook", "fb_page_100002", 0.0, 0),
            ("ZALO_OA_SHOP", "Zalo OA Chăm Sóc Khách Cũ", "zalo_oa", "zalo_oa_200001", 0.0, 0),
            ("SHOPEE_MALL", "Shopee Official Store", "shopee", "shopee_shop_300001", 0.105, 5),
            ("TIKTOK_SHOP", "TikTok Shop Livestream", "tiktok_shop", "tiktok_shop_400001", 0.09, 4),
        ]
        created_channels: dict[str, SalesChannel] = {}
        for code, name, plat, ext_id, fee_rate, safety_buf in channels_seed:
            ch = SalesChannel(
                channel_code=code,
                name=name,
                platform=plat,
                external_id=ext_id,
                default_platform_fee_rate=fee_rate,
                safety_stock_buffer=safety_buf,
                is_active=True,
            )
            session.add(ch)
            await session.flush()
            created_channels[code] = ch

        staff_by_code = {s.staff_code: s for s in (await session.execute(select(Staff))).scalars().all()}
        rr_map = {
            "FB_PAGE_CHINH": ["gia", "phuong", "bich"],
            "FB_PAGE_SALE": ["phuong", "huyen", "chung"],
            "ZALO_OA_SHOP": ["gia", "huyen"],
        }
        for ch_code, scodes in rr_map.items():
            ch_obj = created_channels.get(ch_code)
            if not ch_obj:
                continue
            for sc in scodes:
                st = staff_by_code.get(sc)
                if st:
                    session.add(ChannelStaffAssignment(channel_id=ch_obj.id, staff_id=st.id, is_active=True))
        await session.flush()


async def import_inventory_workbook(session: AsyncSession, xlsx_path: Path) -> dict[str, Any]:
    """Import TỒN KHO 07/2024.xlsx into products, product_variants, combo_pricing_rules, inventory_daily_ledger."""
    if not xlsx_path.exists():
        return {"imported_products": 0, "imported_variants": 0, "warnings": ["File not found"]}

    wb = openpyxl.load_workbook(xlsx_path, data_only=True)
    ws = wb["TỔNG KHO"]

    # Column mapping from row 3: C=28, D=29/S, E=30/M, F=31/L, G=32/XL, H=34/2XL, I=36/3XL, J=4XL
    col_letter = {3: "28", 4: "S", 5: "M", 6: "L", 7: "XL", 8: "2XL", 9: "3XL", 10: "4XL"}
    col_numeric = {3: "28", 4: "29", 5: "30", 6: "31", 7: "32", 8: "34", 9: "36", 10: "4XL"}

    existing_products = {
        p.sku_code: p for p in (await session.execute(select(Product))).scalars().all()
    }
    imported_products = 0
    imported_variants = 0
    warnings: list[str] = []

    current_product_name = ""
    ledger_date_snapshot = date.today()

    for r in range(4, ws.max_row + 1):
        raw_name = ws.cell(r, 1).value
        raw_color = ws.cell(r, 2).value
        if raw_name and str(raw_name).strip():
            current_product_name = str(raw_name).strip()
        if not current_product_name:
            continue

        row_values = [ws.cell(r, c).value for c in range(3, 11)]
        if not any(v is not None for v in row_values) and not raw_color:
            continue

        color = str(raw_color).strip().title() if raw_color and str(raw_color).strip() else "Mặc định"
        sku_code = slugify_sku(current_product_name)
        cost_p, retail_p, combo2_p, cat, scale = infer_pricing_and_category(current_product_name)

        prod = existing_products.get(sku_code)
        if not prod:
            prod = Product(
                sku_code=sku_code,
                name=current_product_name,
                category=cat,
                size_scale=scale,
                cost_price=cost_p,
                retail_price=retail_p,
                weight_kg=0.2 if cat == "sip_nam" else 0.3,
                description=f"Sản phẩm {current_product_name} (Nhóm {cat}), chuẩn form shop, kiểm tra và thử hàng trước khi thanh toán.",
            )
            session.add(prod)
            await session.flush()
            existing_products[sku_code] = prod
            imported_products += 1

            # Add Combo 2 rule
            session.add(
                ComboPricingRule(
                    product_id=prod.id,
                    min_qty=2,
                    bundle_total_price=combo2_p,
                    is_freeship=True,
                    label=f"Combo 2 {current_product_name}",
                )
            )

        size_map = col_numeric if prod.size_scale == "numeric" else col_letter
        for c_idx in range(3, 11):
            raw_val = ws.cell(r, c_idx).value
            if raw_val is None:
                continue
            if isinstance(raw_val, str) and raw_val.strip().startswith("#"):
                warnings.append(f"TỔNG KHO dòng {r} ({current_product_name} - {color}): lỗi công thức '{raw_val}', đặt tồn = 0")
                qty = 0
            else:
                if isinstance(raw_val, str) and not raw_val.strip().isdigit():
                    # Ignore note cells in col J (like J57:J59)
                    continue
                qty = max(0, safe_int(raw_val, 0))

            size_name = size_map[c_idx]
            existing_v = (
                await session.execute(
                    select(ProductVariant).where(
                        ProductVariant.product_id == prod.id,
                        ProductVariant.color == color,
                        ProductVariant.size == size_name,
                    )
                )
            ).scalar_one_or_none()
            if not existing_v:
                v = ProductVariant(
                    product_id=prod.id,
                    color=color,
                    size=size_name,
                    current_stock=qty,
                    low_stock_threshold=5,
                )
                session.add(v)
                await session.flush()
                imported_variants += 1

                # Seed opening/closing snapshot for today
                inbound_sample = 10 if qty >= 25 else 0
                outbound_sample = min(4, max(0, qty // 10))
                opening_sample = max(0, qty - inbound_sample + outbound_sample)
                session.add(
                    InventoryDailyLedger(
                        ledger_date=ledger_date_snapshot,
                        variant_id=v.id,
                        opening_qty=opening_sample,
                        inbound_qty=inbound_sample,
                        outbound_qty=outbound_sample,
                        returned_qty=0,
                        closing_qty=qty,
                        note="Đồng bộ từ TỒN KHO 07/2024",
                    )
                )

    # Also parse daily ledger history from detail sheet "ADD ĐÙI" (first 10 days) as authentic historical ledger sample
    if "ADD ĐÙI" in wb.sheetnames and "SIP_NAM_ADIDAS" in existing_products:
        add_prod = existing_products["SIP_NAM_ADIDAS"]
        variants_by_cs = {
            (v.color.lower(), v.size.upper()): v
            for v in (
                await session.execute(select(ProductVariant).where(ProductVariant.product_id == add_prod.id))
            )
            .scalars()
            .all()
        }
        ws_detail = wb["ADD ĐÙI"]
        size_cols = [(3, "L"), (7, "XL"), (11, "2XL"), (15, "3XL"), (19, "4XL")]
        color_alias = {"đen": "đen", "xám": "xám", "trắng": "trắng", "x than": "xanh than", "x coban": "xanh coban"}
        cur_dt = date(2024, 7, 1)
        for r in range(5, min(ws_detail.max_row + 1, 60)):
            d_val = ws_detail.cell(r, 1).value
            if d_val:
                cur_dt = parse_excel_date(d_val, cur_dt)
            c_val = str(ws_detail.cell(r, 2).value or "").strip().lower()
            mapped_color = color_alias.get(c_val, c_val)
            for col_start, sz in size_cols:
                v = variants_by_cs.get((mapped_color, sz))
                if not v:
                    continue
                op = safe_int(ws_detail.cell(r, col_start).value, 0)
                inb = safe_int(ws_detail.cell(r, col_start + 1).value, 0)
                outb = safe_int(ws_detail.cell(r, col_start + 2).value, 0)
                cl = safe_int(ws_detail.cell(r, col_start + 3).value, op + inb - outb)
                exists_l = (
                    await session.execute(
                        select(InventoryDailyLedger.id).where(
                            InventoryDailyLedger.ledger_date == cur_dt,
                            InventoryDailyLedger.variant_id == v.id,
                        )
                    )
                ).scalar_one_or_none()
                if not exists_l:
                    session.add(
                        InventoryDailyLedger(
                            ledger_date=cur_dt,
                            variant_id=v.id,
                            opening_qty=op,
                            inbound_qty=inb,
                            outbound_qty=outb,
                            returned_qty=0,
                            closing_qty=cl,
                            note="Lịch sử sổ kho ADD ĐÙI 07/2024",
                        )
                    )

    wb.close()
    await session.flush()
    return {"imported_products": imported_products, "imported_variants": imported_variants, "warnings": warnings}


async def import_monthly_orders_workbook(session: AsyncSession, xlsx_path: Path) -> dict[str, Any]:
    """Import THÁNG 5.xlsx order sheets (anonymizing PII) + Purchase Orders + Ad Spends + Current-Month Demo Orders."""
    if not xlsx_path.exists():
        return {"imported_orders": 0}

    existing_order_count = (await session.execute(select(func.count(Order.id)))).scalar_one()
    if existing_order_count > 0:
        return {"imported_orders": existing_order_count, "skipped": True}

    wb = openpyxl.load_workbook(xlsx_path, data_only=True)
    products_map = {p.sku_code: p for p in (await session.execute(select(Product))).scalars().all()}
    staff_map = {s.staff_code.lower(): s for s in (await session.execute(select(Staff))).scalars().all()}
    channels_by_code = {c.channel_code: c for c in (await session.execute(select(SalesChannel))).scalars().all()}
    fb_main_ch = channels_by_code.get("FB_PAGE_CHINH")
    fb_sale_ch = channels_by_code.get("FB_PAGE_SALE")

    skip_sheets = {"dtdk", "Trang tính3"}
    imported_orders = 0
    order_seq = 1
    daily_order_count_by_prod: dict[tuple[date, int], int] = {}

    for sname in wb.sheetnames:
        if sname in skip_sheets:
            continue
        ws = wb[sname]
        if ws.max_row < 2:
            continue

        # Detect header columns dynamically
        headers: dict[str, int] = {}
        for col in range(1, min(ws.max_column + 1, 20)):
            h = str(ws.cell(1, col).value or "").strip().lower()
            if "ngày" in h and "date" not in headers:
                headers["date"] = col
            elif "tên nv" in h or "nhân viên" in h:
                headers["staff"] = col
            elif "tình trạng" in h:
                headers["status"] = col
            elif "tên khách" in h:
                headers["customer"] = col
            elif "sđt" in h or "điện thoại" in h:
                headers["phone"] = col
            elif "địa chỉ" in h:
                headers["address"] = col
            elif "tên sản phẩm" in h or "sản phẩm" in h:
                headers["product"] = col
            elif h in ("sl", "số lượng"):
                headers["qty"] = col
            elif "khối lượng" in h:
                headers["weight"] = col
            elif "giá trị" in h:
                headers["value"] = col
            elif "thu hộ" in h or "cod" in h:
                headers["cod"] = col
            elif "ghi chú" in h:
                headers["note"] = col

        if "product" not in headers or "cod" not in headers:
            continue

        # Ensure product exists for this sheet
        sku_code = slugify_sku(sname)
        cost_p, retail_p, combo2_p, cat, scale = infer_pricing_and_category(sname)
        prod = products_map.get(sku_code)
        if not prod:
            # Try fuzzy matching existing products from inventory sheet
            for k, p_obj in products_map.items():
                if sku_code in k or k in sku_code:
                    prod = p_obj
                    break
        if not prod:
            prod = Product(
                sku_code=sku_code,
                name=sname.strip(),
                category=cat,
                size_scale=scale,
                cost_price=cost_p,
                retail_price=retail_p,
                weight_kg=0.3,
                description=f"Mã sản phẩm {sname.strip()} từ bảng tổng hợp bán hàng Tháng 5.",
            )
            session.add(prod)
            await session.flush()
            products_map[sku_code] = prod
            session.add(
                ComboPricingRule(
                    product_id=prod.id,
                    min_qty=2,
                    bundle_total_price=combo2_p,
                    is_freeship=True,
                    label=f"Combo 2 {sname.strip()}",
                )
            )
            for sz in (["29", "30", "31", "32", "34"] if scale == "numeric" else ["M", "L", "XL", "2XL"]):
                session.add(ProductVariant(product_id=prod.id, color="Mặc định", size=sz, current_stock=25))
            await session.flush()

        for r in range(2, ws.max_row + 1):
            raw_prod_txt = str(ws.cell(r, headers["product"]).value or "").strip()
            raw_cust = str(ws.cell(r, headers.get("customer", 5)).value or "").strip()
            if not raw_prod_txt and not raw_cust:
                continue

            o_date = parse_excel_date(ws.cell(r, headers.get("date", 2)).value, date(2023, 5, 15))
            # Normalize outlier dates inside May 2023 sheet
            if o_date.year != 2023 or o_date.month not in (4, 5):
                o_date = date(2023, 5, min(28, max(1, (order_seq % 28) + 1)))

            staff_raw = str(ws.cell(r, headers.get("staff", 3)).value or "BH").strip()
            staff_obj = staff_map.get(staff_raw.lower())
            status_raw = str(ws.cell(r, headers.get("status", 4)).value or "Đã gửi").strip().lower()
            qty = max(1, safe_int(ws.cell(r, headers.get("qty", 9)).value, 1))
            weight = safe_float(ws.cell(r, headers.get("weight", 10)).value, 0.3)
            goods_val = safe_int(ws.cell(r, headers.get("value", 11)).value, prod.retail_price * qty)
            cod_val = safe_int(ws.cell(r, headers.get("cod", 12)).value, prod.retail_price * qty)
            if cod_val <= 0:
                cod_val = prod.retail_price if qty == 1 else int(prod.retail_price * qty * 0.85)
            note_txt = str(ws.cell(r, headers.get("note", 13)).value or "").strip()

            raw_phone = str(ws.cell(r, headers.get("phone", 6)).value or "")
            raw_addr = str(ws.cell(r, headers.get("address", 7)).value or "")
            province = extract_province(raw_addr)

            # Anonymize PII strictly
            anon_phone = mask_phone(raw_phone) or f"090***{order_seq:04d}"
            anon_name = f"Khách #{order_seq:04d}"
            anon_addr = f"Địa chỉ ẩn danh (Demo), {province}"

            order_type = "exchange" if ("đổi" in note_txt.lower() or "doi" in note_txt.lower()) else "normal"
            h_bucket = int(hashlib.md5(f"{sname}-{r}-{order_seq}".encode()).hexdigest()[:4], 16) % 100

            if "hủy" in status_raw or "huy" in status_raw:
                ghtk_status = -1
            elif "chưa gửi" in status_raw or "chưa có hàng" in status_raw:
                ghtk_status = 1
            else:
                # Realistic distribution matching shop's ~15-17% real return rate
                if h_bucket < 76:
                    ghtk_status = 6  # Đã đối soát
                elif h_bucket < 82:
                    ghtk_status = 5  # Đã giao / chưa đối soát
                elif h_bucket < 97:
                    ghtk_status = 21  # Đã trả hàng xong (Hoàn)
                else:
                    ghtk_status = 10  # Delay

            o_status = map_ghtk_to_order_status(ghtk_status)
            ship_fee = 22000 if province == "Hà Nội" else (35000 if province in ("Hồ Chí Minh", "Cần Thơ", "Kiên Giang", "An Giang") else 30000)

            order_code = f"ORD-2305-{order_seq:05d}"
            order_seq += 1

            # Extract size from raw_prod_txt if present
            sz_match = re.search(r"\b(28|29|30|31|32|34|36|4XL|3XL|2XL|XXL|XL|L|M|S)\b", raw_prod_txt.upper())
            parsed_size = sz_match.group(1) if sz_match else ("30" if prod.size_scale == "numeric" else "L")
            parsed_color = "Đen" if "đen" in raw_prod_txt.lower() else ("Xanh" if "xanh" in raw_prod_txt.lower() else ("Nhạt" if "nhạt" in raw_prod_txt.lower() else ("Đậm" if "đậm" in raw_prod_txt.lower() else "Mặc định")))

            hist_ch = fb_sale_ch if (order_seq % 4 == 0 and fb_sale_ch) else fb_main_ch
            ord_obj = Order(
                order_code=order_code,
                order_date=o_date,
                staff_id=staff_obj.id if staff_obj else None,
                staff_code_raw=staff_raw[:35],
                sales_channel_id=hist_ch.id if hist_ch else None,
                platform_fee_vnd=0,
                source="imported_sheet",
                order_type=order_type,
                status=o_status,
                total_qty=qty,
                weight_kg=weight,
                goods_value=goods_val,
                cod_amount=cod_val,
                total_cost_price=prod.cost_price * qty,
                estimated_ship_fee=30000,
                actual_ship_fee=ship_fee,
                recipient_name=anon_name,
                recipient_phone=anon_phone,
                recipient_address=anon_addr,
                province=province,
                note=note_txt[:300],
            )
            session.add(ord_obj)
            await session.flush()

            session.add(
                OrderItem(
                    order_id=ord_obj.id,
                    product_id=prod.id,
                    sku_name_raw=raw_prod_txt[:240],
                    color=parsed_color,
                    size=parsed_size,
                    qty=qty,
                    unit_cost=prod.cost_price,
                    unit_price=max(1, cod_val // qty),
                )
            )

            session.add(
                GHTKShipment(
                    order_id=ord_obj.id,
                    ghtk_label=f"S1.M5.{order_seq:07d}",
                    partner_id=order_code,
                    status_id=ghtk_status,
                    status_text=GHTK_STATUS_MAP.get(ghtk_status, "Đã tiếp nhận"),
                    ship_fee=ship_fee,
                    cod_amount=cod_val,
                    cod_reconciled=(ghtk_status == 6),
                    delay_reason="Khách hẹn giao lại" if ghtk_status == 10 else "",
                    is_mock=True,
                )
            )
            daily_order_count_by_prod[(o_date, prod.id)] = daily_order_count_by_prod.get((o_date, prod.id), 0) + 1
            imported_orders += 1

    wb.close()

    # Seed realistic DailyAdSpend for May 2023 (~45k/order average FB Message Ads CPA)
    for (sp_date, p_id), cnt in daily_order_count_by_prod.items():
        session.add(
            DailyAdSpend(
                spend_date=sp_date,
                product_id=p_id,
                ads_cost_vnd=cnt * 42000,
                note="Ước tính chi phí FB Message Ads (có thể sửa trực tiếp trên Dashboard)",
            )
        )

    # Seed real Purchase Orders ("Toa hàng") extracted from `dtdk` notes
    if (await session.execute(select(func.count(PurchaseOrder.id)))).scalar_one() == 0:
        qj003 = products_map.get("QJ003_THEU") or next(iter(products_map.values()), None)
        session.add_all(
            [
                PurchaseOrder(
                    po_code="TOA-4MUA-001",
                    factory_name="Xưởng may 4 Mùa (Lý Nhân, Hà Nam)",
                    product_id=qj003.id if qj003 else None,
                    order_date=date(2024, 6, 3),
                    expected_date=date(2024, 7, 15),
                    unit_cost=130000,
                    total_qty=900,
                    deposit_amount=50000000,
                    total_amount=900 * 130000,
                    status="deposited",
                    size_breakdown_json={"29": 120, "30": 200, "31": 200, "32": 180, "34": 120, "36": 80},
                    note="Lô hàng jeans đầu tiên đặt cọc 50tr theo bảng size M-4XL, thanh toán phần còn lại khi giao đủ.",
                ),
                PurchaseOrder(
                    po_code="TOA-BDR-0725",
                    factory_name="Xưởng Bò Dây Rút",
                    product_id=qj003.id if qj003 else None,
                    order_date=date(2024, 7, 25),
                    expected_date=date(2024, 8, 18),
                    unit_cost=125000,
                    total_qty=1000,
                    deposit_amount=40000000,
                    total_amount=1000 * 125000,
                    status="received",
                    size_breakdown_json={"29": {"Đen": 40, "Xanh": 40}, "30": {"Đen": 100, "Xanh": 100}, "31": {"Đen": 100, "Xanh": 100}, "32": {"Đen": 100, "Xanh": 100}, "34": {"Đen": 100, "Xanh": 100}, "36": {"Đen": 60, "Xanh": 60}},
                    note="Bò dây rút 2 màu Đen Xanh báo toa ngày 25/07 (đã nhập kho).",
                ),
            ]
        )

    # Seed 28 live current-month demo orders across all 5 v3 omnichannel sources
    today = date.today()
    sample_prods = [p for p in products_map.values() if p.category in ("jeans", "sip_nam", "short", "jogger")][:8]
    live_statuses = [4, 4, 5, 6, 6, 6, 10, 9, 20, 21, 3, 2]
    provinces_demo = ["Hà Nội", "Hồ Chí Minh", "Đà Nẵng", "Hải Phòng", "Đồng Nai", "Bình Dương", "Nghệ An", "Bắc Ninh"]
    staff_list = list(staff_map.values())
    ch_rotation = [
        channels_by_code.get("FB_PAGE_CHINH"),
        channels_by_code.get("FB_PAGE_SALE"),
        channels_by_code.get("SHOPEE_MALL"),
        channels_by_code.get("TIKTOK_SHOP"),
        channels_by_code.get("ZALO_OA_SHOP"),
        channels_by_code.get("FB_PAGE_CHINH"),
    ]

    for idx in range(1, 29):
        p = sample_prods[idx % len(sample_prods)]
        d_ord = today - timedelta(days=(idx % 12))
        qty = 2 if idx % 3 == 0 else 1
        cod = 600000 if (qty == 2 and p.category == "jeans") else (p.retail_price * qty if qty == 1 else int(p.retail_price * qty * 0.85))
        st_id = live_statuses[idx % len(live_statuses)]
        prov = provinces_demo[idx % len(provinces_demo)]
        s_fee = 22000 if prov == "Hà Nội" else 30000
        ocode = f"ORD-LIVE-{today.strftime('%y%m')}-{idx:04d}"
        st_obj = staff_list[idx % len(staff_list)] if staff_list else None
        live_ch = ch_rotation[idx % len(ch_rotation)]
        live_cod = 30000 if idx in (7, 19) else cod
        plat_fee = int(round(live_cod * live_ch.default_platform_fee_rate)) if (live_ch and live_ch.default_platform_fee_rate > 0) else 0
        src_lbl = live_ch.platform if (live_ch and live_ch.platform in ("shopee", "tiktok_shop", "zalo_oa")) else ("ai_bot" if idx % 2 == 0 else "hybrid")

        o = Order(
            order_code=ocode,
            order_date=d_ord,
            staff_id=st_obj.id if st_obj else None,
            staff_code_raw="AI" if idx % 2 == 0 else (st_obj.staff_code if st_obj else "gia"),
            sales_channel_id=live_ch.id if live_ch else None,
            platform_fee_vnd=plat_fee,
            source=src_lbl,
            order_type="exchange" if idx in (7, 19) else "normal",
            status=map_ghtk_to_order_status(st_id),
            total_qty=qty,
            weight_kg=p.weight_kg * qty,
            goods_value=cod,
            cod_amount=live_cod,
            total_cost_price=p.cost_price * qty,
            estimated_ship_fee=30000,
            actual_ship_fee=s_fee,
            recipient_name=f"Khách Demo #{idx:02d}",
            recipient_phone=f"0987654{idx:03d}",
            recipient_address=f"Số {idx*3} Phố Thời Trang, {prov}",
            province=prov,
            note="Đơn đổi sửa COD 30k thu lại 1 quần" if idx in (7, 19) else p.default_policy_note,
        )
        session.add(o)
        await session.flush()

        session.add(
            OrderItem(
                order_id=o.id,
                product_id=p.id,
                sku_name_raw=f"{p.name} {'2 màu' if qty == 2 else 'Đen'} size {'31' if p.size_scale == 'numeric' else 'XL'}",
                color="Đen",
                size="31" if p.size_scale == "numeric" else "XL",
                qty=qty,
                unit_cost=p.cost_price,
                unit_price=cod // qty,
            )
        )
        session.add(
            GHTKShipment(
                order_id=o.id,
                ghtk_label=f"S1.DEMO.{today.strftime('%m%d')}{idx:04d}",
                partner_id=ocode,
                status_id=st_id,
                status_text=GHTK_STATUS_MAP.get(st_id, "Đang giao"),
                ship_fee=s_fee,
                cod_amount=o.cod_amount,
                cod_reconciled=(st_id == 6),
                delay_reason="Khách không nghe máy lần 1 - cần gọi lại" if st_id in (9, 10) else ("Khách báo rộng muốn đổi size" if st_id == 20 else ""),
                is_mock=True,
            )
        )
        imported_orders += 1

    # Add current-month ad spend
    for d_off in range(0, 12):
        session.add(
            DailyAdSpend(
                spend_date=today - timedelta(days=d_off),
                product_id=sample_prods[0].id if sample_prods else None,
                ads_cost_vnd=350000 + (d_off % 4) * 80000,
                note="Chi phí FB Ads Demo tháng hiện tại",
            )
        )

    await session.flush()
    return {"imported_orders": imported_orders}


async def import_payroll_workbook_and_demo_inbox(session: AsyncSession, xlsx_path: Path) -> dict[str, Any]:
    """Import bảng làm việc.xlsx into shift_logs + seed realistic Pancake Demo Inbox & AI QA Reviews."""
    imported_shifts = 0
    staff_list = (await session.execute(select(Staff))).scalars().all()
    staff_by_code = {s.staff_code: s for s in staff_list}
    primary_qa = staff_by_code.get("gia") or (staff_list[0] if staff_list else None)

    if xlsx_path.exists() and (await session.execute(select(func.count(ShiftLog.id)))).scalar_one() == 0 and primary_qa:
        wb = openpyxl.load_workbook(xlsx_path, data_only=True)
        ws = wb[wb.sheetnames[0]]
        slots = {2: "06:00-07:00", 3: "07:00-08:00", 4: "08:00-09:00", 5: "09:00-10:00", 6: "10:00-11:00"}

        for r in range(2, ws.max_row + 1):
            raw_d = ws.cell(r, 1).value
            if not raw_d:
                continue
            w_date = parse_excel_date(raw_d, date(2023, 5, 1))
            note = str(ws.cell(r, 7).value or "").strip()

            b_val = str(ws.cell(r, 2).value or "").strip().lower()
            if "tết" in b_val or "tet" in b_val:
                session.add(
                    ShiftLog(
                        staff_id=primary_qa.id,
                        work_date=w_date,
                        slot_label="Ca Lễ Tết (5h)",
                        hours=5.0,
                        day_type="holiday_tet",
                        multiplier=3.0,
                        note="Làm Tết (hệ số x3)",
                    )
                )
                imported_shifts += 1
                continue

            found_slot = False
            for c_idx, slot_lbl in slots.items():
                val = str(ws.cell(r, c_idx).value or "").strip().upper()
                if val == "X":
                    found_slot = True
                    is_wknd = w_date.weekday() >= 5
                    session.add(
                        ShiftLog(
                            staff_id=primary_qa.id,
                            work_date=w_date,
                            slot_label=slot_lbl,
                            hours=1.0,
                            day_type="weekend" if is_wknd else "normal",
                            multiplier=1.5 if is_wknd else 1.0,
                            note=note,
                        )
                    )
                    imported_shifts += 1
            if not found_slot and note:
                session.add(
                    ShiftLog(
                        staff_id=primary_qa.id,
                        work_date=w_date,
                        slot_label=note[:30],
                        hours=4.0 if "1-6" not in note else 5.0,
                        day_type="normal",
                        multiplier=1.0,
                        note=f"Ca linh hoạt: {note}",
                    )
                )
                imported_shifts += 1
        wb.close()

        # Also seed current-month shifts across QA team so current-month Payroll Dashboard is ready
        today = date.today()
        qa_team = [s for s in staff_list if s.role in ("qa_reviewer", "sale")]
        slot_names = ["08:00-09:00", "09:00-10:00", "10:00-11:00", "14:00-15:00", "15:00-16:00"]
        for s_idx, st in enumerate(qa_team):
            for d_off in range(0, min(today.day, 15)):
                if d_off > 0 and (d_off + s_idx) % 3 == 0:
                    continue
                wd = date(today.year, today.month, max(1, today.day - d_off))
                is_wknd = wd.weekday() >= 5
                for sl in slot_names[: 5 if s_idx % 2 == 0 else 4]:
                    session.add(
                        ShiftLog(
                            staff_id=st.id,
                            work_date=wd,
                            slot_label=sl,
                            hours=1.0,
                            day_type="weekend" if is_wknd else "normal",
                            multiplier=1.5 if is_wknd else 1.0,
                            note="Ca trực rà soát AI Chatbot",
                        )
                    )
                    imported_shifts += 1

    # Seed Demo Conversations (Pancake-style Inbox) + AI QA Reviews
    if (await session.execute(select(func.count(Conversation.id)))).scalar_one() == 0 and primary_qa:
        demo_threads = [
            {
                "name": "Nguyễn Minh Quân",
                "phone": "0987654001",
                "prov": "Hà Nội",
                "channel": "fb_messenger",
                "tags": ["Hỏi size", "Tiềm năng Combo"],
                "ai_mode": "auto_pilot",
                "status": "pending_qa",
                "msgs": [
                    ("customer", "Shop ơi quần bò QJ003 thêu còn không? Mình cao 1m68 nặng 66kg mặc size nào vừa?"),
                    (
                        "ai_sales",
                        "Dạ chào anh Quân ạ! Với chiều cao 1m68 nặng 66kg, anh mặc quần bò **QJ003 Thêu size 31 (XL)** là vừa đẹp thoải mái ạ.\nHiện kho đang còn sẵn màu Nhạt và Đậm. Giá lẻ 359.000đ/quần, nhưng nếu anh lấy **Combo 2 màu chỉ còn 600.000đ + Freeship toàn quốc** (tiết kiệm 118k). Anh lấy combo 2 màu luôn nha?",
                        0.94,
                        [{"tool": "recommend_size", "args": {"sku": "QJ003_THEU", "height": 168, "weight": 66}, "result": "Size 31 (XL)"}, {"tool": "check_inventory", "args": {"sku": "QJ003_THEU", "size": "31"}, "result": "Còn hàng"}],
                        "accurate",
                    ),
                ],
            },
            {
                "name": "Trần Thanh Hương",
                "phone": "0987654007",
                "prov": "Hồ Chí Minh",
                "channel": "fb_messenger",
                "tags": ["Tra đơn GHTK", "Đơn đổi"],
                "ai_mode": "auto_pilot",
                "status": "open",
                "msgs": [
                    ("customer", "Shop kiểm tra giúp mình đơn SĐT 0987654007 đi đến đâu rồi ạ?"),
                    (
                        "ai_logistics",
                        "Dạ shop đã kiểm tra trên hệ thống GHTK cho SĐT 0987654007:\n- Mã vận đơn: **S1.DEMO** (đơn đổi thu lại 1 quần, COD 30.000đ)\n- Trạng thái hiện tại: **Đang giao hàng / Delay nhẹ** (Shipper báo chưa liên lạc được lần 1).\nChị để ý điện thoại giúp shop để shipper giao lại hôm nay nhé!",
                        0.91,
                        [{"tool": "track_ghtk_order", "args": {"query": "0987654007"}, "result": "Matched live GHTK shipment"}],
                        None,
                    ),
                ],
            },
            {
                "name": "Lê Hoàng Nam (Comment Bài Viết)",
                "phone": "0912345678",
                "prov": "Đà Nẵng",
                "channel": "fb_comment",
                "post_title": "Flash Sale Sịp Nam Adidas Đùi & Chéo 5 Màu",
                "tags": ["Comment chứa SĐT (Đã ẩn)", "Cần duyệt Co-pilot"],
                "ai_mode": "co_pilot",
                "status": "pending_qa",
                "msgs": [
                    ("customer", "Lấy cho anh 1 combo sịp Adidas đùi size 2XL 0912345678 giao Đà Nẵng nhé shop"),
                    (
                        "ai_sales",
                        "Dạ em đã ẩn bình luận chứa SĐT để bảo mật thông tin cho anh Nam và nhắn riêng cho mình ạ! Sịp Nam Adidas Đùi size 2XL hiện còn đủ 5 màu (Đen, Xám, Trắng, Xanh than, Xanh coban). Combo 2 hộp giá ưu đãi + Freeship. Anh cho em xin địa chỉ chi tiết tại Đà Nẵng để lên đơn GHTK nha!",
                        0.82,
                        [{"tool": "check_inventory", "args": {"sku": "SIP_NAM_ADIDAS", "size": "2XL"}, "result": "Còn 42/màu"}],
                        None,
                    ),
                ],
            },
            {
                "name": "Phạm Văn Đức",
                "phone": "0987654015",
                "prov": "Hải Phòng",
                "channel": "fb_messenger",
                "sales_channel_code": "FB_PAGE_SALE",
                "tags": ["Khiếu nại / Chuyển người"],
                "ai_mode": "paused_by_human",
                "status": "handed_off",
                "msgs": [
                    ("customer", "Anh nhận quần QJ02 nam rồi nhưng bị chật bụng, muốn đổi lên 1 size và hỏi mua sỉ 50 chiếc luôn"),
                    (
                        "ai_sales",
                        "Dạ em rất xin lỗi vì quần hơi chật ạ! Shop hỗ trợ đổi size tận nơi qua GHTK (phí ship đổi 30k). Riêng phần báo giá sỉ 50 chiếc, em xin phép chuyển ngay sang quản lý shop trực tiếp tư vấn giá xưởng tốt nhất cho anh nhé!",
                        0.68,
                        [{"tool": "escalate_to_human", "args": {"reason": "Khách hỏi mua sỉ 50 chiếc + đổi size"}, "result": "Đã chuyển nhân viên"}],
                        "minor_edit",
                    ),
                ],
            },
            {
                "name": "Hoàng Thu Trang (Zalo OA)",
                "phone": "0934567890",
                "prov": "Hà Nội",
                "channel": "zalo_oa",
                "sales_channel_code": "ZALO_OA_SHOP",
                "tags": ["Zalo OA", "Khách cũ mua lại"],
                "ai_mode": "hybrid",
                "status": "pending_qa",
                "msgs": [
                    ("customer", "Chào shop, tháng trước mình mua 2 quần QJ003 bên mình mặc rất ưng, giờ muốn lấy thêm 2 cái size 31 qua Zalo có được giữ giá combo 600k freeship không ạ?"),
                    (
                        "ai_sales",
                        "Dạ chào chị Trang khách quen của shop ạ! Qua Zalo OA shop vẫn áp dụng ưu đãi **Combo 2 quần QJ003 giá 600.000đ + Freeship toàn quốc** nhé chị! Size 31 hiện kho còn sẵn màu Nhạt và Đậm, chị xác nhận lại địa chỉ nhận ở Hà Nội để em đẩy đơn GHTK giao nhanh 1-2 ngày ạ.",
                        0.95,
                        [{"tool": "check_inventory", "args": {"sku": "QJ003_THEU", "size": "31"}, "result": "Còn hàng"}, {"tool": "calculate_quote", "args": {"qty": 2}, "result": "Combo 600.000đ + Freeship"}],
                        None,
                    ),
                ],
            },
        ]

        ch_by_code = {c.channel_code: c for c in (await session.execute(select(SalesChannel))).scalars().all()}
        qa_staff = [s for s in staff_list if s.role == "qa_reviewer"] or [primary_qa]
        for t_idx, th in enumerate(demo_threads):
            cust = Customer(
                fb_psid=f"demo_psid_{t_idx+1}",
                full_name=th["name"],
                phone=th["phone"],
                province=th["prov"],
                default_address=f"Khu trung tâm, {th['prov']}",
                total_orders=2 if t_idx in (0, 4) else 1,
                returned_orders=0,
            )
            session.add(cust)
            await session.flush()

            ch_code = th.get("sales_channel_code") or ("FB_PAGE_SALE" if t_idx == 2 else "FB_PAGE_CHINH")
            ch_obj = ch_by_code.get(ch_code)
            conv = Conversation(
                customer_id=cust.id,
                sales_channel_id=ch_obj.id if ch_obj else None,
                channel=th["channel"],
                post_title=th.get("post_title", ""),
                assigned_staff_id=qa_staff[t_idx % len(qa_staff)].id,
                ai_mode=th["ai_mode"],
                tags_json=th["tags"],
                status=th["status"],
                unread_count=1 if th["status"] != "open" else 0,
                last_message_preview=th["msgs"][-1][1][:140],
                last_message_at=datetime.utcnow() - timedelta(minutes=t_idx * 12),
            )
            session.add(conv)
            await session.flush()

            for m_idx, m_tuple in enumerate(th["msgs"]):
                sender = m_tuple[0]
                content = m_tuple[1]
                conf = m_tuple[2] if len(m_tuple) > 2 else None
                tools = m_tuple[3] if len(m_tuple) > 3 else []
                verdict = m_tuple[4] if len(m_tuple) > 4 else None
                is_hidden = (sender == "customer" and th["channel"] == "fb_comment")
                draft_st = "pending_approval" if (th["ai_mode"] == "co_pilot" and sender.startswith("ai_")) else "sent"

                msg = Message(
                    conversation_id=conv.id,
                    sender_type=sender,
                    content=content,
                    ai_confidence=conf,
                    tool_calls_json=tools,
                    draft_status=draft_st,
                    needs_qa=(sender.startswith("ai_") and verdict is None),
                    is_hidden_comment=is_hidden,
                    created_at=datetime.utcnow() - timedelta(minutes=t_idx * 12 + (2 - m_idx)),
                )
                session.add(msg)
                await session.flush()

                if verdict:
                    session.add(
                        AIQAReview(
                            message_id=msg.id,
                            reviewer_staff_id=qa_staff[t_idx % len(qa_staff)].id,
                            verdict=verdict,
                            error_category="tone" if verdict == "minor_edit" else "none",
                            corrected_reply=content if verdict == "minor_edit" else None,
                            added_to_kb=(verdict == "minor_edit"),
                            notes="Đã rà soát mẫu demo",
                        )
                    )

    # Seed sample FB Ad Referral -> Product mappings for Pilot v2
    if (await session.execute(select(func.count(FBAdMapping.id)))).scalar_one() == 0:
        prods_all = (await session.execute(select(Product))).scalars().all()
        p_by_sku = {p.sku_code: p for p in prods_all}
        ad_seeds = [
            ("AD_QJ003_THEU_01", "Quảng cáo Video Quần Bò QJ003 Thêu Combo 600k", "QJ003_THEU", "Camp Jeans QJ003 Tháng 12"),
            ("AD_SIP_ADD_02", "Quảng cáo Sịp Nam Adidas Đùi 5 Màu Co Giãn", "SIP_NAM_ADIDAS", "Camp Sịp Adidas Q4"),
            ("POST_QJ02_NU_03", "Bài ghim Quần Jeans 6 Túi Nữ QJ02 Siêu Hack Dáng", "QJ02_NU", "Camp Jeans Nữ Hot"),
        ]
        for ad_id, title, sku_key, camp in ad_seeds:
            matched_p = p_by_sku.get(sku_key) or next((p for k, p in p_by_sku.items() if sku_key[:5] in k), None)
            if matched_p:
                session.add(
                    FBAdMapping(
                        ad_or_post_id=ad_id,
                        title=title,
                        product_id=matched_p.id,
                        campaign_name=camp,
                    )
                )

    # Seed v3 Monitoring samples (OpenAI Usage, Telegram Alerts, Webhook DLQ, System Audit Log)
    if (await session.execute(select(func.count(LLMUsageLog.id)))).scalar_one() == 0:
        session.add_all(
            [
                LLMUsageLog(agent_name="ai_sales", provider="openai", model="gpt-4o-mini", prompt_tokens=1420, completion_tokens=380, total_tokens=1800, cost_usd=0.00044),
                LLMUsageLog(agent_name="ai_logistics", provider="openai", model="gpt-4o-mini", prompt_tokens=980, completion_tokens=260, total_tokens=1240, cost_usd=0.00030),
                LLMUsageLog(agent_name="ai_bi_analyst", provider="openai", model="gpt-4o-mini", prompt_tokens=2200, completion_tokens=510, total_tokens=2710, cost_usd=0.00064),
            ]
        )

    if (await session.execute(select(func.count(WebhookEvent.id)))).scalar_one() == 0:
        session.add_all(
            [
                WebhookEvent(event_uid="fb:demo_msg_001", source="facebook", status="processed", retry_count=0, payload_json={"page": "FB_PAGE_CHINH"}, processed_at=datetime.utcnow() - timedelta(minutes=25)),
                WebhookEvent(event_uid="shopee:SPX-DEMO-8801", source="shopee", status="processed", retry_count=0, payload_json={"order": "SPX-DEMO-8801"}, processed_at=datetime.utcnow() - timedelta(minutes=12)),
                WebhookEvent(event_uid="tiktok_shop:TT-ERR-9042", source="tiktok_shop", status="failed_dlq", retry_count=1, last_error="HTTP 503 TikTok Open API tạm gián đoạn — chờ bấm Retry trên /monitoring", payload_json={"external_order_id": "TT-ERR-9042", "sku_code": "QJ003_THEU"}),
            ]
        )

    if (await session.execute(select(func.count(TelegramAlertLog.id)))).scalar_one() == 0:
        session.add_all(
            [
                TelegramAlertLog(
                    alert_type="low_stock",
                    severity="critical",
                    title="HẾT SẠCH HÀNG: QJ003 THEU (Nhạt - Size 30)",
                    message="SKU `QJ003_THEU` size 30 tồn thực = 0. Hệ thống đã đồng bộ đặt tồn = 0 trên Shopee & TikTok Shop để chống quá bán.",
                    delivered=True,
                    delivery_mode="demo_logged",
                ),
                TelegramAlertLog(
                    alert_type="webhook_dlq",
                    severity="warning",
                    title="1 sự kiện Webhook TikTok Shop đang chờ Retry trong DLQ",
                    message="Event `tiktok_shop:TT-ERR-9042` lỗi tạm thời 503. Admin có thể bấm Retry ngay tại trang /monitoring.",
                    delivered=True,
                    delivery_mode="demo_logged",
                ),
            ]
        )

    if (await session.execute(select(func.count(SystemAuditLog.id)))).scalar_one() == 0:
        session.add_all(
            [
                SystemAuditLog(actor_code="admin", action="system_bootstrap", entity_type="platform", entity_id="v3.0", details_json={"channels": 5, "alembic_head": "0001_v3_initial"}),
                SystemAuditLog(actor_code="admin", action="channel_sync", entity_type="marketplace_stock", entity_id="all", details_json={"safety_stock_buffer": "Shopee=5, TikTok=4"}),
            ]
        )

    await session.flush()
    return {"imported_shifts": imported_shifts}


async def run_full_seed(session: AsyncSession) -> dict[str, Any]:
    await seed_defaults(session)
    inv_res = await import_inventory_workbook(session, settings.data_dir / "ton_kho_07_2024.xlsx")
    ord_res = await import_monthly_orders_workbook(session, settings.data_dir / "thang_5.xlsx")
    pay_res = await import_payroll_workbook_and_demo_inbox(session, settings.data_dir / "bang_lam_viec.xlsx")
    await session.commit()
    return {"inventory": inv_res, "orders": ord_res, "payroll": pay_res}
