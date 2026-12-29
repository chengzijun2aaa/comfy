from __future__ import annotations

import asyncio
import io
from typing import Dict, Optional

from PIL import Image, ImageEnhance, ImageOps

from ..models import TemplateSpec
from .base import ProviderRequest, ProviderResult, RetouchProvider


CATEGORY_LOOKS = {
    "cosplay": {"brightness": 1.05, "contrast": 1.13, "color": 1.10, "tint": (215, 224, 248), "tint_alpha": 0.11},
    "portrait": {"brightness": 1.03, "contrast": 1.05, "color": 0.96, "tint": (244, 224, 210), "tint_alpha": 0.09},
    "scene_vfx": {"brightness": 1.04, "contrast": 1.12, "color": 1.08, "tint": (208, 228, 245), "tint_alpha": 0.12},
    "commercial_portrait": {"brightness": 1.04, "contrast": 1.08, "color": 0.98, "tint": (235, 238, 244), "tint_alpha": 0.06},
    "ecommerce": {"brightness": 1.05, "contrast": 1.10, "color": 1.06, "tint": (250, 246, 240), "tint_alpha": 0.08},
    "local_biz": {"brightness": 1.06, "contrast": 1.11, "color": 1.15, "tint": (255, 214, 170), "tint_alpha": 0.10},
    "food": {"brightness": 1.04, "contrast": 1.12, "color": 1.18, "tint": (255, 210, 160), "tint_alpha": 0.11},
    "interior": {"brightness": 1.08, "contrast": 1.06, "color": 1.04, "tint": (235, 242, 248), "tint_alpha": 0.07},
    "comfy": {"brightness": 1.04, "contrast": 1.07, "color": 1.03, "tint": (236, 228, 220), "tint_alpha": 0.08},
}


class MockProvider(RetouchProvider):
    """零成本本地演示引擎：模拟真实云端队列与风格调色，用于联调完整接单流程."""

    name = "mock"

    def is_configured(self, settings: Dict[str, str], template: Optional[TemplateSpec] = None) -> bool:
        return True

    async def run(self, req: ProviderRequest) -> ProviderResult:
        if req.on_progress:
            await req.on_progress(22, "mock_prepare")
        await asyncio.sleep(0.18)
        if req.on_progress:
            await req.on_progress(60, "mock_stylize")

        with Image.open(req.input_path) as raw:
            img = ImageOps.exif_transpose(raw).convert("RGB")
            look = CATEGORY_LOOKS.get(req.template.category, CATEGORY_LOOKS["ecommerce"])
            img = ImageEnhance.Brightness(img).enhance(look["brightness"])
            img = ImageEnhance.Contrast(img).enhance(look["contrast"])
            img = ImageEnhance.Color(img).enhance(look["color"])
            tint_layer = Image.new("RGB", img.size, look["tint"])
            img = Image.blend(img, tint_layer, look["tint_alpha"])
            buf = io.BytesIO()
            img.save(buf, format="PNG")
            image_bytes = buf.getvalue()

        await asyncio.sleep(0.12)
        if req.on_progress:
            await req.on_progress(82, "mock_done")

        return ProviderResult(
            image_bytes=image_bytes,
            ext=".png",
            model=f"mock-studio/{req.template.category}",
            remote_task_id=f"mock_{req.seed}",
            cost_usd=0.0,
            metadata={
                "demo_mode": True,
                "note": "当前使用零成本本地演示引擎，配置 API Key 后可切换至真实云端生图模型。",
            },
        )
