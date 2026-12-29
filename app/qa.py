from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx
from PIL import Image, ImageFilter, ImageOps, ImageStat

from .providers.base import image_to_data_url


def _laplacian_sharpness(gray: Image.Image) -> float:
    """Fast CPU sharpness proxy using Pillow edge-detection variance."""
    small = gray.copy()
    small.thumbnail((512, 512), Image.Resampling.BILINEAR)
    if min(small.size) < 3:
        return 0.0
    edges = small.filter(ImageFilter.Kernel((3, 3), [-1, -1, -1, -1, 8, -1, -1, -1, -1], 1, 0))
    # Pillow leaves a one-pixel border untouched. Exclude it from the variance.
    edges = edges.crop((1, 1, small.width - 1, small.height - 1))
    stat = ImageStat.Stat(edges)
    return float(stat.var[0]) if stat.var else 0.0


def measure_image(path: Path) -> dict:
    with Image.open(path) as raw:
        image = ImageOps.exif_transpose(raw).convert("RGB")
    gray = image.convert("L")
    hist = gray.histogram()
    total = image.width * image.height
    return {
        "width": image.width, "height": image.height,
        "sharpness": round(_laplacian_sharpness(gray), 1),
        "brightness": round(ImageStat.Stat(gray).mean[0], 1),
        "clipped_high_pct": round(100 * sum(hist[248:]) / total, 1),
        "clipped_low_pct": round(100 * sum(hist[:8]) / total, 1),
        "saturation_pct": round(ImageStat.Stat(image.convert("HSV").getchannel("S")).mean[0] / 2.55, 1),
    }


def photo_review(path: Path, original: Path | None = None) -> dict:
    """Local, descriptive checks for creation. Never score subject identity or taste."""
    m = measure_image(path)
    before = measure_image(original) if original else None
    tips, edits, effects = [], [], []
    if max(m["width"], m["height"]) < 768:
        tips.append("分辨率较低，建议换用大尺寸原图。")
    if m["sharpness"] < 110:
        tips.append("细节偏少，请放大检查主体是否清晰。")
        edits.append("轻微增强主体纹理，避免锐化光晕和虚构细节")
    elif before and m["sharpness"] < before["sharpness"] * .55:
        tips.append("整体锐度明显下降，请检查主体细节和磨皮程度。")
        edits.append("减少磨皮，保留原始纹理")
    if m["clipped_high_pct"] > 12 or m["brightness"] > 205:
        tips.append("亮部较多，检查白色区域是否丢失细节。")
        edits.append("保护亮部层次，保留纯白背景")
    if m["clipped_low_pct"] > 18 or m["brightness"] < 65:
        tips.append("暗部较多，检查主体是否需要补光。")
        edits.append("轻提主体暗部，保留环境明暗关系")
    if m["saturation_pct"] > 56:
        tips.append("颜色较浓，建议核对肤色或商品颜色。")
        edits.append("适当降低过饱和色彩，保持主体本色")
    if before:
        for key, label, threshold, unit in (("brightness","平均亮度",8,""),
                                             ("saturation_pct","平均饱和度",5," 个百分点")):
            change = m[key] - before[key]
            if abs(change) >= threshold:
                effects.append(f"{label}{'提高' if change > 0 else '降低'} {abs(change):.1f}{unit}")
        if abs(m["width"] / m["height"] - before["width"] / before["height"]) > .025:
            effects.append("画幅有变化，请核对裁切")
        if not effects:
            effects.append("画幅、平均亮度和饱和度接近原图")
    return {"metrics": m, "tips": tips, "effects": effects, "suggestion": "，".join(edits)}


def evaluate_local_qa(original_path: Path, output_path: Path) -> Dict[str, Any]:
    """Zero-cost CPU objective image QA checking sharpness, exposure clipping, saturation, and resolution."""
    flags: List[str] = []
    score = 92

    metrics = measure_image(output_path)
    w, h = metrics["width"], metrics["height"]
    sharpness = metrics["sharpness"]
    clipped_high = metrics["clipped_high_pct"] / 100
    clipped_low = metrics["clipped_low_pct"] / 100
    sat_mean = metrics["saturation_pct"] / 100

    with Image.open(original_path) as orig_src:
        orig_gray = ImageOps.exif_transpose(orig_src).convert("L")
        orig_sharpness = max(1.0, _laplacian_sharpness(orig_gray))

    sharp_ratio = sharpness / orig_sharpness

    if max(w, h) < 768:
        score -= 10
        flags.append("分辨率偏低 (<768px)，建议放大或用 high 档")
    if sharpness < 110:
        score -= 14
        flags.append("画面偏软/疑似模糊，建议查五官与文字清晰度")
    elif sharp_ratio < 0.55:
        score -= 8
        flags.append("细节锐度低于原图，可能存在过度磨皮/塑料感")
    if clipped_high > 0.12:
        score -= 12
        flags.append(f"高光过曝占比 {clipped_high*100:.1f}%，注意高光细节")
    if clipped_low > 0.18:
        score -= 9
        flags.append(f"暗部死黑占比 {clipped_low*100:.1f}%，层次可能偏闷")
    if sat_mean > 0.56:
        score -= 8
        flags.append("饱和度偏高，小心 AI 廉价糖水/HDR 感")

    score = max(20, min(99, int(round(score))))
    level = "pass" if score >= 82 else ("warn" if score >= 65 else "risk")
    summary = "客观体检通过" if not flags else "；".join(flags[:3])

    return {
        "score": score,
        "level": level,
        "mode": "local_cpu",
        "flags": flags,
        "summary": summary,
        "metrics": metrics,
    }


async def evaluate_vision_qa(
    original_path: Path,
    output_path: Path,
    preserve_notes: str,
    settings: Dict[str, str],
) -> Optional[Dict[str, Any]]:
    """Optional VLM inspection (OpenAI-compatible /chat/completions) when enabled in settings."""
    if str(settings.get("enable_vision_qa", "false")).lower() not in ("true", "1", "yes"):
        return None
    api_key = (settings.get("openai_api_key") or "").strip()
    if not api_key:
        return None
    base_url = (settings.get("openai_base_url") or "https://api.openai.com/v1").rstrip("/")
    model = (settings.get("vision_qa_model") or "gpt-4.1-mini").strip()

    prompt = (
        "你是商业修图质检总监。请对比图1(原图)和图2(修图成片)，严格按JSON返回：\n"
        '{"score": 0-100整数, "identity_ok": true/false, "plastic_risk": true/false, '
        '"artifact_flags": ["具体中文问题，没有则空数组"], "summary": "一句中文质检结论"}\n'
        f"客户要求必须保留：{preserve_notes or '五官/文字Logo/材质纹理'}。"
    )
    payload = {
        "model": model,
        "temperature": 0.1,
        "response_format": {"type": "json_object"},
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt},
                    {"type": "image_url", "image_url": {"url": image_to_data_url(original_path)}},
                    {"type": "image_url", "image_url": {"url": image_to_data_url(output_path)}},
                ],
            }
        ],
    }
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(45.0, connect=10.0)) as client:
            resp = await client.post(
                f"{base_url}/chat/completions",
                headers={"Authorization": f"Bearer {api_key}"},
                json=payload,
            )
            if resp.status_code >= 400:
                return None
            content = resp.json()["choices"][0]["message"]["content"]
            parsed = json.loads(content)
            score = max(0, min(100, int(parsed.get("score", 80))))
            flags = [str(x) for x in (parsed.get("artifact_flags") or [])]
            if parsed.get("plastic_risk"):
                flags.append("检测到塑料/蜡像磨皮风险")
            if parsed.get("identity_ok") is False:
                flags.append("五官或商品主体一致性存疑")
            level = "pass" if score >= 82 else ("warn" if score >= 65 else "risk")
            return {
                "score": score,
                "level": level,
                "mode": f"vision:{model}",
                "flags": flags,
                "summary": str(parsed.get("summary") or "；".join(flags) or "视觉质检通过"),
            }
    except Exception:
        return None


async def run_qa_check(
    original_path: Path,
    output_path: Path,
    preserve_notes: str,
    settings: Dict[str, str],
) -> Dict[str, Any]:
    vision = await evaluate_vision_qa(original_path, output_path, preserve_notes, settings)
    if vision:
        return vision
    return evaluate_local_qa(original_path, output_path)
