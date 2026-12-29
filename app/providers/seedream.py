from __future__ import annotations

import base64
from typing import Dict, Optional

import httpx

from ..models import TemplateSpec
from .base import (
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


class SeedreamArkProvider(RetouchProvider):
    """字节 Seedream（火山方舟 / BytePlus ModelArk /api/v3/images/generations）."""

    name = "seedream"

    def is_configured(self, settings: Dict[str, str], template: Optional[TemplateSpec] = None) -> bool:
        return bool(settings.get("ark_api_key", "").strip())

    async def run(self, req: ProviderRequest) -> ProviderResult:
        api_key = req.settings.get("ark_api_key", "").strip()
        if not api_key:
            raise ProviderError("未配置 ARK_API_KEY，请在设置面板填写或切换为 Mock 演示模式")
        base_url = (req.settings.get("ark_base_url") or "https://ark.cn-beijing.volces.com/api/v3").rstrip("/")
        model = (req.settings.get("seedream_model") or "dola-seedream-5-5-261028").strip()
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
        payload = {
            "model": model,
            "prompt": req.prompt,
            "response_format": "url",
            "size": size,
        }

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
                img_resp = await client.get(first["url"])
                img_resp.raise_for_status()
                img_bytes = img_resp.content
            elif first.get("b64_json"):
                img_bytes = base64.b64decode(first["b64_json"])
            else:
                raise ProviderError("Seedream 返回既无 url 也无 b64_json")

        return ProviderResult(
            image_bytes=img_bytes,
            ext=detect_image_ext(img_bytes),
            model=model,
            remote_task_id=str(data.get("created", "")),
            cost_usd=QUALITY_COST_USD.get(req.quality, 0.038),
            metadata={"size": size, "base_url": base_url},
        )
