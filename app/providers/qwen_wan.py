from __future__ import annotations

import asyncio
import base64
from typing import Any, Dict, List, Optional

import httpx

from ..models import TemplateSpec
from .base import (
    fetch_result,
    ProviderError,
    ProviderRequest,
    ProviderResult,
    RetouchProvider,
    detect_image_ext,
    image_to_data_url,
)

QUALITY_COST_USD = {
    "low": 0.02,
    "medium": 0.035,
    "high": 0.055,
}


def _ratio_to_dashscope_size(ratio: str, quality: str) -> str:
    high = quality == "high"
    mapping = {
        "1:1": "1536*1536" if high else "1024*1024",
        "3:4": "1152*1536" if high else "960*1280",
        "4:5": "1152*1440" if high else "960*1200",
        "2:3": "1024*1536" if high else "896*1344",
        "9:16": "960*1712" if high else "720*1280",
        "4:3": "1536*1152" if high else "1280*960",
        "3:2": "1536*1024" if high else "1344*896",
        "16:9": "1712*960" if high else "1280*720",
    }
    return mapping.get(ratio, "1024*1024")


def _extract_image_ref(payload: Dict[str, Any]) -> tuple[Optional[str], Optional[bytes]]:
    output = payload.get("output") or {}
    # Multimodal generation response: output.choices[0].message.content[]
    for choice in output.get("choices") or []:
        msg = choice.get("message") or {}
        for item in msg.get("content") or []:
            if isinstance(item, dict):
                if item.get("image"):
                    val = str(item["image"])
                    if val.startswith("data:") and "," in val:
                        return None, base64.b64decode(val.split(",", 1)[1])
                    return val, None
                if item.get("url"):
                    return str(item["url"]), None
    # Async image-synthesis response: output.results[0].url
    for res in output.get("results") or []:
        if isinstance(res, dict) and res.get("url"):
            return str(res["url"]), None
    return None, None


class QwenWanProvider(RetouchProvider):
    """Alibaba DashScope / Bailian adapter for Qwen-Image-2.0 / qwen-image-edit-max / Wan 2.7."""

    name = "qwen_wan"

    def is_configured(self, settings: Dict[str, str], template: Optional[TemplateSpec] = None) -> bool:
        return bool(settings.get("dashscope_api_key", "").strip())

    async def run(self, req: ProviderRequest) -> ProviderResult:
        api_key = req.settings.get("dashscope_api_key", "").strip()
        if not api_key:
            raise ProviderError("未配置 DASHSCOPE_API_KEY，请在设置面板填写或切换其他引擎")
        base_url = (
            req.settings.get("dashscope_base_url") or "https://dashscope.aliyuncs.com/api/v1"
        ).rstrip("/")
        model = (req.settings.get("dashscope_image_model") or "qwen-image-edit-max").strip()
        size = _ratio_to_dashscope_size(req.aspect_ratio, req.quality)

        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }
        content_parts: List[Dict[str, Any]] = []
        if not req.text_only:
            content_parts.append({"image": image_to_data_url(req.input_path)})
            for ref_path in req.extra_image_paths[:4]:
                if ref_path.is_file():
                    content_parts.append({"image": image_to_data_url(ref_path)})
            if req.mask_path and req.mask_path.is_file():
                content_parts.append({"image": image_to_data_url(req.mask_path)})
        content_parts.append({"text": req.prompt})

        params: Dict[str, Any] = {
            "n": 1,
            "size": size,
            "watermark": False,
        }
        if req.seed:
            params["seed"] = int(req.seed) % 2147483647
        neg = (req.template.negative_constraints or "").strip()
        if neg:
            params["negative_prompt"] = neg[:500]

        payload: Dict[str, Any] = {
            "model": model,
            "input": {"messages": [{"role": "user", "content": content_parts}]},
            "parameters": params,
        }
        url = f"{base_url}/services/aigc/multimodal-generation/generation"

        if req.on_progress:
            await req.on_progress(25, "dashscope_submit")

        async with httpx.AsyncClient(timeout=httpx.Timeout(180.0, connect=20.0), follow_redirects=True) as client:
            resp = await client.post(url, headers=headers, json=payload)
            if resp.status_code >= 400:
                raise ProviderError(f"阿里百炼请求失败 (HTTP {resp.status_code}): {resp.text[:400]}")
            data = resp.json()

            # Support async task polling if gateway returns task_id without immediate image
            img_url, img_bytes = _extract_image_ref(data)
            task_id = str((data.get("output") or {}).get("task_id") or data.get("request_id") or "")
            if not img_url and not img_bytes and (data.get("output") or {}).get("task_id"):
                tid = str(data["output"]["task_id"])
                task_url = f"{base_url}/tasks/{tid}"
                for attempt in range(90):
                    await asyncio.sleep(2.0)
                    poll = await fetch_result(client, task_url, headers={"Authorization": f"Bearer {api_key}"})
                    if poll.status_code >= 400:
                        raise ProviderError(f"阿里百炼任务查询失败 (HTTP {poll.status_code}): {poll.text[:300]}")
                    pdata = poll.json()
                    status = str((pdata.get("output") or {}).get("task_status") or "").upper()
                    if req.on_progress:
                        await req.on_progress(min(80, 30 + attempt * 2), f"dashscope_{status.lower() or 'polling'}")
                    if status == "SUCCEEDED":
                        img_url, img_bytes = _extract_image_ref(pdata)
                        data = pdata
                        break
                    if status in ("FAILED", "CANCELED", "UNKNOWN"):
                        raise ProviderError(f"阿里百炼任务失败: {str(pdata.get('output') or pdata)[:300]}")

            if req.on_progress:
                await req.on_progress(75, "dashscope_download")

            if img_url:
                img_resp = await fetch_result(client, img_url)
                img_resp.raise_for_status()
                img_bytes = img_resp.content
            if not img_bytes:
                raise ProviderError(f"阿里百炼返回缺少图片: {str(data)[:260]}")

        return ProviderResult(
            image_bytes=img_bytes,
            ext=detect_image_ext(img_bytes),
            model=model,
            remote_task_id=task_id,
            cost_usd=QUALITY_COST_USD.get(req.quality, 0.035),
            metadata={"size": size, "base_url": base_url},
        )
