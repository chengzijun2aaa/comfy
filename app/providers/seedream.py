from __future__ import annotations

import base64
from typing import Any, Dict, Optional

import httpx

from ..models import TemplateSpec
from .base import (
    fetch_result,
    ProviderError,
    ProviderRequest,
    ProviderResult,
    RetouchProvider,
    aspect_ratio_to_seedream_size,
    detect_image_ext,
    image_to_data_url,
)

QUALITY_COST_USD = {
    "low": 0.025,
    "medium": 0.038,
    "high": 0.06,
}

FOUR_K_SIZES = {
    "1:1": "3072x3072",
    "3:4": "2688x3584",
    "4:5": "2560x3200",
    "2:3": "2496x3744",
    "9:16": "2160x3840",
    "4:3": "3584x2688",
    "3:2": "3744x2496",
    "16:9": "3840x2160",
}


class SeedreamArkProvider(RetouchProvider):
    """字节 Seedream（火山方舟 / BytePlus ModelArk /api/v3/images/generations）."""

    name = "seedream"

    def is_configured(self, settings: Dict[str, str], template: Optional[TemplateSpec] = None) -> bool:
        return bool(settings.get("ark_api_key", "").strip())

    async def run(self, req: ProviderRequest) -> ProviderResult:
        api_key = req.settings.get("ark_api_key", "").strip()
        if not api_key:
            raise ProviderError("未配置 ARK_API_KEY，请在设置面板填写或切换其他引擎")
        base_url = (req.settings.get("ark_base_url") or "https://ark.cn-beijing.volces.com/api/v3").rstrip("/")
        default_model = (
            "dola-seedream-5-5-261028" if "bytepluses.com" in base_url.lower() else "doubao-seedream-5-5-261028"
        )
        model = (req.settings.get("seedream_model") or default_model).strip()
        res_tier = (req.settings.get("seedream_resolution") or "2k").strip().lower()
        if res_tier == "4k" and req.quality == "high":
            size = FOUR_K_SIZES.get(req.aspect_ratio, "3072x3072")
        else:
            size = aspect_ratio_to_seedream_size(req.aspect_ratio, req.quality)

        url = f"{base_url}/images/generations"
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }
        images = [] if req.text_only else [image_to_data_url(req.input_path)]
        for ref_path in req.extra_image_paths:
            if ref_path.is_file():
                images.append(image_to_data_url(ref_path))
        payload: Dict[str, Any] = {
            "model": model,
            "prompt": req.prompt,
            "response_format": "url",
            "size": size,
            "watermark": False,
        }
        if req.seed:
            payload["seed"] = int(req.seed) % 2147483647
        if images:
            payload["image"] = images
        if req.on_progress:
            await req.on_progress(25, "seedream_submit")

        async with httpx.AsyncClient(timeout=httpx.Timeout(180.0, connect=20.0), follow_redirects=True) as client:
            resp = await client.post(url, headers=headers, json=payload)
            if resp.status_code >= 400:
                raise ProviderError(f"Seedream 请求失败 (HTTP {resp.status_code}): {resp.text[:400]}")
            data = resp.json()

            if req.on_progress:
                await req.on_progress(75, "seedream_download")

            items = data.get("data") or []
            if not items:
                raise ProviderError(f"Seedream 返回为空: {str(data)[:300]}")
            first = items[0]
            if first.get("url"):
                img_resp = await fetch_result(client, first["url"])
                img_resp.raise_for_status()
                img_bytes = img_resp.content
            elif first.get("b64_json"):
                img_bytes = base64.b64decode(first["b64_json"])
            else:
                raise ProviderError("Seedream 返回既无 url 也无 b64_json")

        est_cost = QUALITY_COST_USD.get(req.quality, 0.038)
        if res_tier == "4k" and req.quality == "high":
            est_cost = 0.09
        return ProviderResult(
            image_bytes=img_bytes,
            ext=detect_image_ext(img_bytes),
            model=model,
            remote_task_id=str(data.get("created", "")),
            cost_usd=est_cost,
            metadata={"size": size, "base_url": base_url, "resolution_tier": res_tier},
        )
