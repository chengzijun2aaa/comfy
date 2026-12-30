from __future__ import annotations

import base64
import json
import re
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
from .gemini import GeminiImageProvider
from .openai_gpt import OpenAIGptImageProvider
from .qwen_wan import QwenWanProvider

ALLOWED_PROTOCOLS = ("openai_images", "openai_chat_image", "gemini", "dashscope")
_DATA_URL_RE = re.compile(r"data:image/[a-zA-Z0-9.+-]+;base64,([A-Za-z0-9+/=\s]+)")
_HTTP_IMG_RE = re.compile(r"https?://[^\s)\]>\"']+\.(?:png|jpe?g|webp)(?:\?[^\s)\]>\"']*)?", re.IGNORECASE)


def parse_custom_channels(settings: Dict[str, str]) -> List[Dict[str, Any]]:
    raw = (settings.get("custom_channels_json") or "[]").strip()
    try:
        parsed = json.loads(raw)
    except (ValueError, TypeError):
        return []
    if not isinstance(parsed, list):
        return []
    out: List[Dict[str, Any]] = []
    for item in parsed:
        if not isinstance(item, dict):
            continue
        cid = str(item.get("id") or "").strip()
        if not cid or not re.match(r"^[a-zA-Z0-9_-]{2,40}$", cid):
            continue
        proto = str(item.get("protocol") or "openai_images").strip()
        if proto not in ALLOWED_PROTOCOLS:
            proto = "openai_images"
        try:
            cost = max(0.0, float(item.get("flat_cost_cny") or 0.0))
        except (ValueError, TypeError):
            cost = 0.0
        out.append(
            {
                "id": cid,
                "name": str(item.get("name") or cid).strip()[:60],
                "protocol": proto,
                "base_url": str(item.get("base_url") or "").strip().rstrip("/"),
                "api_key": str(item.get("api_key") or "").strip(),
                "model": str(item.get("model") or "").strip(),
                "flat_cost_cny": cost,
                "enabled": bool(item.get("enabled", True)),
            }
        )
    return out


def find_custom_channel(settings: Dict[str, str], channel_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
    channels = parse_custom_channels(settings)
    if channel_id:
        for ch in channels:
            if ch["id"] == channel_id:
                return ch
        return None
    for ch in channels:
        if ch["enabled"] and ch["api_key"] and ch["base_url"] and ch["model"]:
            return ch
    return None


class CustomChannelProvider(RetouchProvider):
    """Generic multi-channel aggregator adapter (OneAPI/NewAPI/OpenRouter/Relay proxies)."""

    def __init__(self, channel_id: Optional[str] = None) -> None:
        self.channel_id = channel_id
        self.name = f"custom:{channel_id}" if channel_id else "custom_api"

    def is_configured(self, settings: Dict[str, str], template: Optional[TemplateSpec] = None) -> bool:
        ch = find_custom_channel(settings, self.channel_id)
        return bool(ch and ch["enabled"] and ch["api_key"] and ch["base_url"] and ch["model"])

    async def run(self, req: ProviderRequest) -> ProviderResult:
        ch = find_custom_channel(req.settings, self.channel_id)
        if not ch or not ch["enabled"] or not ch["api_key"] or not ch["base_url"] or not ch["model"]:
            raise ProviderError("自定义渠道未配置完整，请在设置面板检查 Base URL、Key 和模型 ID")

        proto = ch["protocol"]
        if proto == "openai_images":
            adapted = {
                **req.settings,
                "openai_api_key": ch["api_key"],
                "openai_base_url": ch["base_url"],
                "openai_image_model": ch["model"],
            }
            sub_req = ProviderRequest(**{**req.__dict__, "settings": adapted})
            res = await OpenAIGptImageProvider().run(sub_req)
            res.metadata = {**res.metadata, "channel_id": ch["id"], "channel_name": ch["name"], "protocol": proto}
            return res

        if proto == "gemini":
            adapted = {
                **req.settings,
                "gemini_api_key": ch["api_key"],
                "gemini_base_url": ch["base_url"],
                "gemini_image_model": ch["model"],
            }
            sub_req = ProviderRequest(**{**req.__dict__, "settings": adapted})
            res = await GeminiImageProvider().run(sub_req)
            res.metadata = {**res.metadata, "channel_id": ch["id"], "channel_name": ch["name"], "protocol": proto}
            return res

        if proto == "dashscope":
            adapted = {
                **req.settings,
                "dashscope_api_key": ch["api_key"],
                "dashscope_base_url": ch["base_url"],
                "dashscope_image_model": ch["model"],
            }
            sub_req = ProviderRequest(**{**req.__dict__, "settings": adapted})
            res = await QwenWanProvider().run(sub_req)
            res.metadata = {**res.metadata, "channel_id": ch["id"], "channel_name": ch["name"], "protocol": proto}
            return res

        # openai_chat_image: OpenAI-compatible /chat/completions returning image data URL or markdown URL
        content: List[Dict[str, Any]] = [{"type": "text", "text": req.prompt}]
        if not req.text_only:
            content.append({"type": "image_url", "image_url": {"url": image_to_data_url(req.input_path)}})
            for p in req.extra_image_paths:
                if p.is_file():
                    content.append({"type": "image_url", "image_url": {"url": image_to_data_url(p)}})
        payload = {
            "model": ch["model"],
            "messages": [{"role": "user", "content": content}],
        }
        headers = {"Authorization": f"Bearer {ch['api_key']}", "Content-Type": "application/json"}
        if req.on_progress:
            await req.on_progress(25, "custom_chat_submit")
        async with httpx.AsyncClient(timeout=httpx.Timeout(180.0, connect=20.0), follow_redirects=True) as client:
            resp = await client.post(f"{ch['base_url']}/chat/completions", headers=headers, json=payload)
            if resp.status_code >= 400:
                raise ProviderError(f"自定义渠道请求失败 (HTTP {resp.status_code}): {resp.text[:350]}")
            data = resp.json()
            msg = ((data.get("choices") or [{}])[0].get("message") or {})
            img_bytes: Optional[bytes] = None
            # Check OpenRouter-style message.images[]
            for im in msg.get("images") or []:
                url_val = (im.get("image_url") or {}).get("url") if isinstance(im, dict) else ""
                if url_val and url_val.startswith("data:") and "," in url_val:
                    img_bytes = base64.b64decode(url_val.split(",", 1)[1])
                    break
                if url_val and url_val.startswith("http"):
                    ir = await fetch_result(client, url_val)
                    ir.raise_for_status()
                    img_bytes = ir.content
                    break
            raw_content = msg.get("content") or ""
            if not img_bytes and isinstance(raw_content, list):
                for part in raw_content:
                    if isinstance(part, dict) and part.get("type") == "image_url":
                        u = (part.get("image_url") or {}).get("url") or ""
                        if u.startswith("data:") and "," in u:
                            img_bytes = base64.b64decode(u.split(",", 1)[1])
                            break
                        if u.startswith("http"):
                            ir = await fetch_result(client, u)
                            ir.raise_for_status()
                            img_bytes = ir.content
                            break
                    elif isinstance(part, dict) and part.get("text"):
                        raw_text = str(part["text"])
                        m_b64 = _DATA_URL_RE.search(raw_text)
                        if m_b64:
                            img_bytes = base64.b64decode(m_b64.group(1))
                            break
            elif not img_bytes and isinstance(raw_content, str):
                m_b64 = _DATA_URL_RE.search(raw_content)
                if m_b64:
                    img_bytes = base64.b64decode(m_b64.group(1))
                else:
                    m_url = _HTTP_IMG_RE.search(raw_content)
                    if m_url:
                        ir = await fetch_result(client, m_url.group(0))
                        ir.raise_for_status()
                        img_bytes = ir.content
        if not img_bytes:
            raise ProviderError("自定义渠道返回中未解析出图片内容")
        return ProviderResult(
            image_bytes=img_bytes,
            ext=detect_image_ext(img_bytes),
            model=ch["model"],
            remote_task_id=str(data.get("id", "")),
            cost_usd=0.04,
            metadata={"channel_id": ch["id"], "channel_name": ch["name"], "protocol": proto},
        )
