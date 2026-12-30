from __future__ import annotations

import base64
import io
from typing import Dict, Optional

import httpx
from PIL import Image, ImageOps

from ..models import TemplateSpec
from .base import (
    fetch_result,
    ProviderError,
    ProviderRequest,
    ProviderResult,
    RetouchProvider,
    aspect_ratio_to_openai_size,
    detect_image_ext,
    guess_mime,
)

QUALITY_COST_USD = {
    "low": 0.011,
    "medium": 0.053,
    "high": 0.195,
}


class OpenAIGptImageProvider(RetouchProvider):
    """OpenAI / OpenAI 兼容的 GPT Image /v1/images/edits 适配器."""

    name = "openai_gpt"

    def is_configured(self, settings: Dict[str, str], template: Optional[TemplateSpec] = None) -> bool:
        return bool(settings.get("openai_api_key", "").strip())

    async def run(self, req: ProviderRequest) -> ProviderResult:
        api_key = req.settings.get("openai_api_key", "").strip()
        if not api_key:
            raise ProviderError("未配置 OPENAI_API_KEY，请在设置面板填写或切换为 Mock 演示模式")
        base_url = (req.settings.get("openai_base_url") or "https://api.openai.com/v1").rstrip("/")
        model = (req.settings.get("openai_image_model") or "gpt-image-2").strip()
        size = aspect_ratio_to_openai_size(req.aspect_ratio)
        quality = req.quality if req.quality in ("low", "medium", "high") else "medium"

        endpoint = "/images/generations" if req.text_only else "/images/edits"
        url = base_url + endpoint
        headers = {"Authorization": f"Bearer {api_key}"}

        # gpt-image-2+ 原生高保真处理输入图，官方要求省略旧版 input_fidelity 参数
        form_data = {
            "model": model,
            "prompt": req.prompt,
            "size": size,
            "quality": quality,
            "n": "1",
        }
        if not req.text_only and model.startswith("gpt-image-1"):
            form_data["input_fidelity"] = "high"

        if req.text_only:
            body = {"json": {**form_data, "n": 1}}
        else:
            paths = [req.input_path] + [p for p in req.extra_image_paths if p.is_file()]
            files = [("image[]", (p.name, p.read_bytes(), guess_mime(p))) for p in paths]
            if req.mask_path:
                with Image.open(req.input_path) as original, Image.open(req.mask_path) as selection:
                    mask = Image.new("RGBA", original.size)
                    mask.putalpha(ImageOps.invert(selection.convert("L").resize(original.size, Image.Resampling.NEAREST)))
                    buf = io.BytesIO()
                    mask.save(buf, "PNG")
                    files.append(("mask", ("mask.png", buf.getvalue(), "image/png")))
            body = {"data": form_data, "files": files}

        if req.on_progress:
            await req.on_progress(25, "openai_submit")

        async with httpx.AsyncClient(timeout=httpx.Timeout(180.0, connect=20.0), follow_redirects=True) as client:
            resp = await client.post(url, headers=headers, **body)
            if resp.status_code >= 400:
                detail = resp.text[:400]
                raise ProviderError(f"OpenAI GPT Image 请求失败 (HTTP {resp.status_code}): {detail}")
            payload = resp.json()

            if req.on_progress:
                await req.on_progress(75, "openai_decode")

            data_list = payload.get("data") or []
            if not data_list:
                raise ProviderError(f"OpenAI 返回为空: {str(payload)[:300]}")
            item = data_list[0]
            if item.get("b64_json"):
                img_bytes = base64.b64decode(item["b64_json"])
            elif item.get("url"):
                img_resp = await fetch_result(client, item["url"])
                img_resp.raise_for_status()
                img_bytes = img_resp.content
            else:
                raise ProviderError("OpenAI 返回既无 b64_json 也无 url")

        est_cost = QUALITY_COST_USD.get(quality, 0.053)
        return ProviderResult(
            image_bytes=img_bytes,
            ext=detect_image_ext(img_bytes),
            model=model,
            remote_task_id=str(payload.get("created", "")),
            cost_usd=est_cost,
            metadata={"size": size, "quality": quality, "endpoint": endpoint},
        )
