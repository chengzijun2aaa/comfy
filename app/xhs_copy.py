from __future__ import annotations

from typing import Any, Dict, List

from .models import TemplateSpec


CATEGORY_HASHTAGS: Dict[str, List[str]] = {
    "cosplay": ["#COS后期", "#漫展场照拯救", "#二次元破壁", "#国风COS", "#修图前后对比", "#拒绝AI塑料感"],
    "portrait": ["#人像精修", "#废片拯救", "#胶片感调色", "#修图接单", "#高级感人像", "#原图直出感"],
    "scene_vfx": ["#氛围感大片", "#场景特效修图", "#手机摄影救片", "#电影感调色", "#小红书修图", "#旅行废片拯救"],
    "commercial_portrait": ["#个人IP形象照", "#职场形象照", "#婚纱精修", "#高级感棚拍", "#商业修图"],
    "ecommerce": ["#电商主图优化", "#AI商拍", "#视觉降本", "#网店美工", "#产品摄影", "#货对板"],
    "local_biz": ["#餐饮菜品修图", "#外卖主图优化", "#民宿翻新", "#门店视觉", "#探店调色"],
    "comfy": ["#ComfyUI工作流", "#混合修图", "#AI修图", "#商业后期", "#细节控"],
}


def generate_xhs_content_kit(order: Dict[str, Any], templates_used: List[TemplateSpec]) -> Dict[str, Any]:
    """Generate ready-to-post Xiaohongshu viral titles, body, hashtags, and pinned comment CTA."""
    from .templates import FEATURED_CODES, templates as registry
    featured_count = len(FEATURED_CODES)
    total_count = len(registry.list_all())
    primary = templates_used[0] if templates_used else None
    cat = primary.category if primary else "portrait"
    hook = (primary.viral_hook if primary and primary.viral_hook else "告别塑料感！手机废片秒变真实电影级大片")
    vfx_list: List[str] = []
    for t in templates_used:
        for v in t.vfx_elements:
            if v not in vfx_list:
                vfx_list.append(v)
    vfx_line = "、".join(vfx_list[:6]) or "自然光影、胶片颗粒、五官与材质锁定"
    codes_line = " / ".join(f"{t.code} {t.name}" for t in templates_used[:4]) or "多套预设风格"

    titles = [
        hook,
        f"别再找假面磨皮了！这套【{primary.name if primary else '质感精修'}】放大 300% 都有真实纹理",
        f"前后反差太离谱了…原图随手拍 → 电影级成片，只加了 {vfx_line}",
        f"求问这组 {primary.subcategory_label if primary else '氛围感'} 后期是不是真的用单反拍的？",
        f"接单复盘：客户发来普通原图，按模板编号 [{codes_line}] 直接出正片",
    ]

    body = (
        f"很多宝子吐槽 AI 修图一眼假：脸变了、毛孔没了、道具和瓶身字全糊成一团。\n\n"
        f"这次这组单用的是我们工作台的预设工作流：{codes_line}\n"
        f"核心重点就 3 个：\n"
        f"1️⃣ 严锁主体：五官骨相、美瞳/假发发丝、衣服纹路、商品 Logo 全部优先保留\n"
        f"2️⃣ 真实光影融合：{vfx_line}，把环境反光和接触阴影真正打到人物/产品边缘\n"
        f"3️⃣ 电影光学收尾：不拉死白磨皮，保留自然颗粒和肤质通透过渡\n\n"
        f"👉 左滑/放大看细节对比，这组你给打几分？\n"
        f"需要看 {featured_count} 款主推精选菜单（全库 {total_count} 款可选，支持带参考图定制场景），评论区扣【{primary.code if primary else '菜单'}】发你参考~"
    )

    tags = CATEGORY_HASHTAGS.get(cat, CATEGORY_HASHTAGS["portrait"])
    pinned_comment = (
        f"统一回复：本组模板编号是【{codes_line}】。\n"
        f"可带原图测样片看真实质感（先发水印预览确认满意再出高清原图），"
        f"需要选片报价单的宝子戳我或留个关键词【修图】~"
    )

    full_text = (
        "【小红书爆款标题备选 5 条】\n"
        + "\n".join(f"{idx+1}. {t}" for idx, t in enumerate(titles))
        + "\n\n【正文文案】\n"
        + body
        + "\n\n【推荐标签】\n"
        + " ".join(tags)
        + "\n\n【置顶评论引导】\n"
        + pinned_comment
    )

    return {
        "order_id": order["id"],
        "order_name": order["name"],
        "titles": titles,
        "body": body,
        "hashtags": tags,
        "pinned_comment": pinned_comment,
        "full_text": full_text,
    }


def estimate_order_quote(
    image_count: int,
    unit_cost_usd: float,
    quality: str,
    variants: int,
    suggested_unit_price_cny: float,
    usd_to_cny: float = 7.25,
    retry_factor: float = 1.25,
    rush_multiplier: float = 1.0,
    discount_rate: float = 1.0,
    flat_cost_cny: float = 0.0,
) -> Dict[str, Any]:
    """Transparent unit economics calculator supporting flat per-image pricing."""
    if flat_cost_cny > 0:
        per_try_cny = flat_cost_cny
        gpu_post_cny = 0.0
    else:
        q_mult = {"low": 0.45, "medium": 1.0, "high": 2.1}.get(quality, 1.0)
        per_try_cny = unit_cost_usd * q_mult * usd_to_cny
        gpu_post_cny = 0.05
    total_calls = max(1, image_count) * max(1, variants) * retry_factor
    hard_cost_cny = round(total_calls * per_try_cny + image_count * gpu_post_cny, 2)
    break_even_cny = round(hard_cost_cny * 1.2, 2)
    # Apply gentle bundle discount automatically for 5+ and 9+ images
    bundle_mult = 0.85 if image_count >= 9 else (0.90 if image_count >= 5 else 1.0)
    raw_quote = image_count * suggested_unit_price_cny * bundle_mult * rush_multiplier * discount_rate
    recommended_quote_cny = round(max(raw_quote, break_even_cny * 3.0), 1)
    profit_cny = round(recommended_quote_cny - hard_cost_cny, 2)
    margin_pct = round((profit_cny / recommended_quote_cny) * 100, 1) if recommended_quote_cny > 0 else 0.0
    bundle_note = "（已享九宫格 85 折）" if image_count >= 9 else ("（已享 5 张套餐 9 折）" if image_count >= 5 else "")

    quote_msg = (
        f"【修图方案报价参考】\n"
        f"• 数量：{image_count} 张原图（含每图 {variants} 版候选挑片，质量档位 {quality}）\n"
        f"• 标准流程：保留五官/原穿搭/真毛孔 → 实景与光影融合 → 光学调色收尾 → 水印预览确认 → 无水印原图\n"
        f"• 预计报价：¥{recommended_quote_cny:g}（折合 ¥{round(recommended_quote_cny / max(1, image_count), 1):g}/张）{bundle_note}"
        + (" · 加急" if rush_multiplier > 1.0 else "")
        + "\n• 修改边界：含 2 次小微调，确认满意后交付高清无水印图。"
    )
    return {
        "hard_cost_cny": hard_cost_cny,
        "break_even_cny": break_even_cny,
        "recommended_quote_cny": recommended_quote_cny,
        "profit_cny": profit_cny,
        "margin_pct": margin_pct,
        "estimated_calls": round(total_calls, 1),
        "quote_message": quote_msg,
    }
