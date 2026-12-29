from __future__ import annotations

import hashlib
import random
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import httpx
from app.config import settings


GHTK_STATUS_MAP: dict[int, str] = {
    -1: "Hủy đơn hàng",
    1: "Chưa tiếp nhận",
    2: "Đã tiếp nhận",
    3: "Đã lấy hàng / Đã nhập kho",
    4: "Đã điều phối giao hàng / Đang giao hàng",
    5: "Đã giao hàng / Chưa đối soát",
    6: "Đã đối soát",
    7: "Không lấy được hàng",
    8: "Hoãn lấy hàng",
    9: "Không giao được hàng",
    10: "Delay giao hàng",
    11: "Đã đối soát công nợ trả hàng",
    12: "Đã điều phối lấy hàng / Đang lấy hàng",
    20: "Đang trả hàng (Hoàn)",
    21: "Đã trả hàng xong (Hoàn về kho)",
}


def map_ghtk_to_order_status(status_id: int) -> str:
    if status_id == -1:
        return "cancelled"
    if status_id in (1, 2, 3, 12):
        return "sent_ghtk"
    if status_id == 4:
        return "delivering"
    if status_id in (5, 6):
        return "delivered"
    if status_id in (7, 8, 9, 10):
        return "delayed"
    if status_id == 20:
        return "returning"
    if status_id in (11, 21):
        return "returned"
    return "sent_ghtk"


@dataclass
class GHTKFeeResult:
    fee: int
    insurance_fee: int
    delivery_type: str
    estimated_days: str
    is_mock: bool


@dataclass
class GHTKCreateOrderResult:
    success: bool
    label: str
    partner_id: str
    fee: int
    status_id: int
    status_text: str
    estimated_deliver_time: str
    is_mock: bool
    raw_response: dict[str, Any]


class GHTKClient:
    """Unified GHTK client supporting both Real GHTK API and Demo Mock Sandbox."""

    def __init__(self) -> None:
        self.base_url = settings.ghtk_base_url.rstrip("/")
        self.token = settings.ghtk_api_token
        self.partner_code = settings.ghtk_partner_code

    @property
    def use_mock(self) -> bool:
        return settings.demo_mode or not (self.token and self.partner_code)

    def _headers(self) -> dict[str, str]:
        return {
            "Token": self.token,
            "X-Client-Source": self.partner_code,
            "Content-Type": "application/json",
        }

    async def calculate_fee(
        self,
        province: str,
        district: str = "",
        address: str = "",
        weight_gram: int = 300,
        value: int = 359000,
        transport: str = "road",
    ) -> GHTKFeeResult:
        if self.use_mock:
            prov_norm = (province or "").lower()
            if any(k in prov_norm for k in ["hà nội", "ha noi", "hn"]):
                base_fee = 22000
                est = "1-2 ngày"
            elif any(k in prov_norm for k in ["hồ chí minh", "hcm", "sài gòn", "tp.hcm", "đồng nai", "bình dương", "cần thơ", "đà nẵng"]):
                base_fee = 35000 if transport == "fly" else 30000
                est = "2-3 ngày" if transport == "fly" else "3-4 ngày"
            else:
                base_fee = 30000
                est = "2-4 ngày"

            extra_weight = max(0, (weight_gram - 500) // 500) * 5000
            ins_fee = 5000 if value >= 1000000 else 0
            return GHTKFeeResult(
                fee=base_fee + extra_weight,
                insurance_fee=ins_fee,
                delivery_type=transport,
                estimated_days=est,
                is_mock=True,
            )

        params = {
            "pick_province": settings.shop_pick_province,
            "pick_district": settings.shop_pick_district,
            "province": province or "Hà Nội",
            "district": district or "Cầu Giấy",
            "address": address,
            "weight": max(100, weight_gram),
            "value": max(0, value),
            "transport": transport,
        }
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.get(f"{self.base_url}/services/shipment/fee", params=params, headers=self._headers())
            data = resp.json()
            fee_info = data.get("fee", {})
            return GHTKFeeResult(
                fee=int(fee_info.get("fee", 30000)),
                insurance_fee=int(fee_info.get("insurance_fee", 0)),
                delivery_type=str(fee_info.get("delivery_type", transport)),
                estimated_days="2-3 ngày",
                is_mock=False,
            )

    async def create_order(
        self,
        order_code: str,
        recipient_name: str,
        recipient_phone: str,
        recipient_address: str,
        province: str,
        district: str,
        ward: str,
        cod_amount: int,
        goods_value: int,
        products_payload: list[dict[str, Any]],
        note: str = "",
        is_freeship: bool = True,
    ) -> GHTKCreateOrderResult:
        if self.use_mock:
            fee_res = await self.calculate_fee(
                province=province,
                district=district,
                address=recipient_address,
                weight_gram=int(sum(p.get("weight", 0.3) * p.get("quantity", 1) for p in products_payload) * 1000),
                value=goods_value,
            )
            digest = hashlib.md5(f"{order_code}-{datetime.utcnow().isoformat()}-{random.randint(1,9999)}".encode()).hexdigest()[:8].upper()
            label = f"S1.DEMO.{digest}"
            return GHTKCreateOrderResult(
                success=True,
                label=label,
                partner_id=order_code,
                fee=fee_res.fee,
                status_id=2,
                status_text=GHTK_STATUS_MAP[2],
                estimated_deliver_time=fee_res.estimated_days,
                is_mock=True,
                raw_response={"success": True, "order": {"label": label, "partner_id": order_code, "fee": fee_res.fee, "status_id": 2}},
            )

        body = {
            "products": products_payload,
            "order": {
                "id": order_code,
                "pick_name": settings.shop_pick_name,
                "pick_address": settings.shop_pick_address,
                "pick_province": settings.shop_pick_province,
                "pick_district": settings.shop_pick_district,
                "pick_ward": settings.shop_pick_ward,
                "pick_tel": settings.shop_pick_tel,
                "tel": recipient_phone,
                "name": recipient_name,
                "address": recipient_address,
                "province": province or "Hà Nội",
                "district": district or "Cầu Giấy",
                "ward": ward or "Dịch Vọng",
                "is_freeship": "1" if is_freeship else "0",
                "pick_money": cod_amount,
                "value": goods_value,
                "note": note,
            },
        }
        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.post(f"{self.base_url}/services/shipment/order", json=body, headers=self._headers())
            data = resp.json()
            order_data = data.get("order", {})
            st = int(order_data.get("status_id", 2))
            return GHTKCreateOrderResult(
                success=bool(data.get("success")),
                label=str(order_data.get("label", "")),
                partner_id=order_code,
                fee=int(order_data.get("fee", 30000)),
                status_id=st,
                status_text=GHTK_STATUS_MAP.get(st, "Đã tiếp nhận"),
                estimated_deliver_time=str(order_data.get("estimated_deliver_time", "2-3 ngày")),
                is_mock=False,
                raw_response=data,
            )

    async def get_order_status(self, tracking_order: str) -> dict[str, Any]:
        if self.use_mock:
            return {
                "success": True,
                "is_mock": True,
                "label": tracking_order,
                "message": "Trạng thái được đồng bộ từ GHTK Mock Sandbox trong database cục bộ.",
            }
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.get(f"{self.base_url}/services/shipment/v2/{tracking_order}", headers=self._headers())
            return resp.json()


ghtk_client = GHTKClient()
