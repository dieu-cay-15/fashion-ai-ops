from __future__ import annotations

import json
import re
from typing import Any

import httpx
from app.config import settings


async def generate_llm_response(
    system_prompt: str,
    user_prompt: str,
    provider_override: str | None = None,
    model_override: str | None = None,
    image_urls: list[str] | None = None,
    temperature: float = 0.25,
) -> tuple[str | None, str]:
    """
    Pilot v2 LLM Client: ưu tiên OpenAI API (`gpt-4o-mini`) hỗ trợ đầy đủ Chat tiếng Việt + Multimodal Vision
    (nhận diện ảnh sản phẩm khách gửi qua Facebook Messenger), hỗ trợ fallback Google Gemini hoặc
    Tool-Grounded Demo Engine khi chưa điền API Key.
    """
    provider = (provider_override or settings.llm_provider or "openai").lower()

    use_openai = (provider in ("openai", "auto") and bool(settings.openai_api_key))
    use_gemini = (provider == "gemini" and bool(settings.gemini_api_key)) or (
        provider == "auto" and not use_openai and bool(settings.gemini_api_key)
    )

    if use_openai:
        model = model_override or settings.openai_model or "gpt-4o-mini"
        url = f"{settings.openai_base_url.rstrip('/')}/chat/completions"
        headers = {"Authorization": f"Bearer {settings.openai_api_key}", "Content-Type": "application/json"}

        # Multimodal Vision payload if customer attached screenshots/photos
        if image_urls:
            user_content: Any = [{"type": "text", "text": user_prompt}]
            for img in image_urls[:3]:
                if img.startswith("http") or img.startswith("data:image"):
                    user_content.append({"type": "image_url", "image_url": {"url": img, "detail": "low"}})
        else:
            user_content = user_prompt

        payload = {
            "model": model,
            "temperature": temperature,
            "max_tokens": 900,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_content},
            ],
        }
        try:
            async with httpx.AsyncClient(timeout=25.0) as client:
                resp = await client.post(url, headers=headers, json=payload)
                if resp.status_code == 200:
                    data = resp.json()
                    txt = data["choices"][0]["message"]["content"].strip()
                    if txt:
                        return txt, f"openai:{model}"
        except Exception:
            pass

    if use_gemini:
        model = model_override or settings.gemini_model or "gemini-2.5-flash"
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        payload = {
            "system_instruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
            "generationConfig": {"temperature": temperature, "maxOutputTokens": 900},
        }
        try:
            async with httpx.AsyncClient(timeout=25.0) as client:
                resp = await client.post(url, params={"key": settings.gemini_api_key}, json=payload)
                if resp.status_code == 200:
                    data = resp.json()
                    cands = data.get("candidates", [])
                    if cands:
                        parts = cands[0].get("content", {}).get("parts", [])
                        txt = "".join(p.get("text", "") for p in parts).strip()
                        if txt:
                            return txt, f"gemini:{model}"
        except Exception:
            pass

    return None, "tool_grounded_demo"


async def identify_product_from_image(
    image_urls: list[str],
    catalog: list[dict[str, Any]],
) -> dict[str, Any]:
    """
    Dùng OpenAI `gpt-4o-mini` Vision đối chiếu ảnh chụp màn hình/ảnh mẫu khách gửi với danh mục SKU shop.
    Nếu chưa điền OPENAI_API_KEY, thực hiện đối chiếu demo từ tên/metadata ảnh để kiểm chứng luồng Vision.
    """
    if not image_urls:
        return {"matched_sku": None, "confidence": 0.0, "visual_notes": ""}

    if settings.openai_api_key:
        catalog_brief = "\n".join(
            f"- {p['sku_code']}: {p['name']} (nhóm {p['category']}, màu: {', '.join(p.get('available_colors', [])[:4])})"
            for p in catalog[:35]
        )
        sys_p = (
            "Bạn là chuyên gia nhận diện sản phẩm thời trang từ ảnh chụp màn hình khách gửi trên Facebook. "
            "Hãy đối chiếu ảnh với danh sách SKU của shop và trả về JSON thuần: "
            '{"matched_sku": "<SKU_CODE hoặc null>", "detected_color": "<màu hoặc null>", "visual_notes": "<mô tả ngắn>", "confidence": 0.85}.'
        )
        user_p = f"Danh mục sản phẩm hiện có của shop:\n{catalog_brief}\nHãy xác định mã SKU khớp nhất với ảnh khách gửi."
        raw_txt, provider = await generate_llm_response(sys_p, user_p, provider_override="openai", image_urls=image_urls, temperature=0.1)
        if raw_txt:
            m = re.search(r"\{.*\}", raw_txt, re.DOTALL)
            if m:
                try:
                    parsed = json.loads(m.group(0))
                    parsed["provider"] = provider
                    return parsed
                except json.JSONDecodeError:
                    pass

    # Deterministic Demo Vision matcher (matches hint keywords inside filename/URL or picks primary jeans SKU)
    hint_text = " ".join(image_urls).lower()
    for p in catalog:
        sku_low = p["sku_code"].lower()
        if any(tok in hint_text for tok in sku_low.split("_") if len(tok) >= 3):
            return {
                "matched_sku": p["sku_code"],
                "detected_color": p["available_colors"][0] if p.get("available_colors") else "Đen",
                "visual_notes": f"Vision Demo nhận diện khớp mẫu {p['name']} từ ảnh khách gửi",
                "confidence": 0.86,
                "provider": "vision_demo",
            }
    fallback_p = next((p for p in catalog if "QJ003" in p["sku_code"]), catalog[0] if catalog else None)
    return {
        "matched_sku": fallback_p["sku_code"] if fallback_p else None,
        "detected_color": "Xanh",
        "visual_notes": f"Vision Demo nhận diện ảnh mẫu quần/áo tương đồng {fallback_p['name'] if fallback_p else ''} (nên để QA xác nhận ảnh)",
        "confidence": 0.79,
        "provider": "vision_demo",
    }
