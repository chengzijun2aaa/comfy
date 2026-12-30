from __future__ import annotations

import base64
from typing import Any, Dict, List, Optional

import httpx

from ..models import TemplateSpec
from .base import (
    ProviderError,
    ProviderRequest,
    ProviderResult,
    RetouchProvider,
    detect_image_ext,
    guess_mime,
)

QUALITY_COST_USD = {
    "low": 0.02,
    "medium": 0.04,
    "high": 0.09,
}

QUALITY_IMAGE_SIZE = {
    "low": "1K",
    "medium": "1K",
    "high": "2K",
}


class GeminiImageProvider(RetouchProvider):
    """Google Gemini native image generation & editing adapter (Nano Banana 2/3 family)."""

    name = "gemini"

    def is_configured(self, settings: Dict[str, str], template: Optional[TemplateSpec] = None) -> bool:
        return bool(settings.get("gemini_api_key", "").strip())

    async def run(self, req: ProviderRequest) -> ProviderResult:
        api_key = req.settings.get("gemini_api_key", "").strip()
        if not api_key:
            raise ProviderError("未配置 GEMINI_API_KEY，请在设置面板填写或切换其他引擎")
        base_url = (
            req.settings.get("gemini_base_url") or "https://generativelanguage.googleapis.com/v1beta"
        ).rstrip("/")
        model = (req.settings.get("gemini_image_model") or "gemini-3.1-flash-image").strip()
        model_path = model if model.startswith("models/") else f"models/{model}"
        url = f"{base_url}/{model_path}:generateContent"

        parts: List[Dict[str, Any]] = []
        if not req.text_only:
            raw_bytes = req.input_path.read_bytes()
            parts.append(
                {
                    "inlineData": {
                        "mimeType": guess_mime(req.input_path),
                        "data": base64.b64encode(raw_bytes).decode("ascii"),
                    }
                }
            )
            for ref_path in req.extra_image_paths[:13]:
                if ref_path.is_file():
                    parts.append(
                        {
                            "inlineData": {
                                "mimeType": guess_mime(ref_path),
                                "data": base64.b64encode(ref_path.read_bytes()).decode("ascii"),
                            }
                        }
                    )
            if req.mask_path and req.mask_path.is_file():
                parts.append(
                    {
                        "text": "The following grayscale mask marks editable regions in white and strictly protected regions in black. Only modify white regions."
                    }
                )
                parts.append(
                    {
                        "inlineData": {
                            "mimeType": guess_mime(req.mask_path),
                            "data": base64.b64encode(req.mask_path.read_bytes()).decode("ascii"),
                        }
                    }
                )

        parts.append({"text": req.prompt})

        image_config: Dict[str, Any] = {}
        if req.aspect_ratio in ("1:1", "2:3", "3:2", "3:4", "4:3", "4:5", "5:4", "9:16", "16:9", "21:9"):
            image_config["aspectRatio"] = req.aspect_ratio
        if "pro" in model.lower() or "flash-image" in model.lower() or "nano-banana" in model.lower():
            image_config["imageSize"] = QUALITY_IMAGE_SIZE.get(req.quality, "1K")

        gen_cfg: Dict[str, Any] = {"responseModalities": ["IMAGE", "TEXT"]}
        if image_config:
            gen_cfg["imageConfig"] = image_config

        payload: Dict[str, Any] = {
            "contents": [{"role": "user", "parts": parts}],
            "generationConfig": gen_cfg,
        }
        headers = {
            "x-goog-api-key": api_key,
            "Content-Type": "application/json",
        }

        if req.on_progress:
            await req.on_progress(25, "gemini_submit")

        async with httpx.AsyncClient(timeout=httpx.Timeout(180.0, connect=20.0), follow_redirects=True) as client:
            resp = await client.post(url, headers=headers, json=payload)
            if resp.status_code >= 400:
                raise ProviderError(f"Gemini 请求失败 (HTTP {resp.status_code}): {resp.text[:400]}")
            data = resp.json()

        if req.on_progress:
            await req.on_progress(75, "gemini_decode")

        img_bytes: Optional[bytes] = None
        for cand in data.get("candidates") or []:
            content = cand.get("content") or {}
            for part in content.get("parts") or []:
                inline = part.get("inlineData") or part.get("inline_data")
                if isinstance(inline, dict) and inline.get("data"):
                    img_bytes = base64.b64decode(inline["data"])
                    break
            if img_bytes:
                break

        if not img_bytes:
            finish_reason = ""
            cands = data.get("candidates") or []
            if cands:
                finish_reason = str(cands[0].get("finishReason") or "")
            if finish_reason.upper() in ("SAFETY", "RECITATION", "PROHIBITED_CONTENT", "IMAGE_SAFETY"):
                raise ProviderError(f"Gemini 安全策略拦截 ({finish_reason})")
            raise ProviderError(f"Gemini 返回中未找到图片数据: {str(data)[:260]}")

        return ProviderResult(
            image_bytes=img_bytes,
            ext=detect_image_ext(img_bytes),
            model=model,
            remote_task_id=str(data.get("responseId", "")),
            cost_usd=QUALITY_COST_USD.get(req.quality, 0.04),
            metadata={"aspect_ratio": req.aspect_ratio, "image_size": image_config.get("imageSize", "")},
        )
