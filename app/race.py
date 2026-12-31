"""Short-lived estimates bound to the chosen inputs and effective pricing."""
import math
import time
import uuid
from fastapi import HTTPException

from .config import config
from .database import db
from .providers import get_provider, is_valid_provider_id, provider_label
from .providers import flux_fal, gemini, openai_gpt, qwen_wan, seedream
from .providers.custom_api import find_custom_channel
from .templates import templates

rates = dict(openai_gpt=openai_gpt, gemini=gemini, seedream=seedream,
             flux_fal=flux_fal, qwen_wan=qwen_wan)
quotes = {}
GPT_MODELS = {"gpt-image-2", "gpt-image-2.5-flare", "gpt-image-2.5-sunburst",
              "gpt-image-2.6-flare", "gpt-image-2.6-sunburst"}


def price(provider, quality, settings, spec):
    if provider == "mock":
        return 0, "本机演示"
    key = {"openai_gpt":"openai", "gemini":"gemini", "qwen_wan":"dashscope"}.get(provider)
    flat = settings.get(f"{key}_flat_cost_cny") if key else None
    if provider.startswith("custom"):
        channel = find_custom_channel(settings,provider.partition(":")[2] or None)
        flat = (channel or {}).get("flat_cost_cny")
    try:
        fixed = float(flat or 0)
        rate = float(settings.get("usd_to_cny") or config.usd_to_cny)
        usd = rates[provider].QUALITY_COST_USD[quality] if provider in rates else (
            spec.est_cost_usd if provider=="runninghub" else .04)
        if provider=="seedream" and quality=="high" and (settings.get("seedream_resolution") or "").lower()=="4k":
            usd = .09
        cost = fixed or rate*usd
        if not math.isfinite(cost) or cost<=0:
            raise ValueError()
    except (ValueError,TypeError,OverflowError):
        raise HTTPException(422,"请检查汇率与渠道单价")
    return round(cost,6), "渠道固定价" if fixed else "参考估算"


def calculate(order_id, body):
    order = db.get_order_detail(order_id)
    group = next((g for g in (order or {}).get("groups",[]) if g["id"]==body.group_id),None)
    if not group:
        raise HTTPException(404,"找不到订单分组")
    if group["id"].startswith("arc_"):
        raise HTTPException(409,"归档作品请从原配方返修")
    spec = templates.get(group["template_id"])
    if not spec:
        raise HTTPException(422,"模板不存在")
    available = [i["id"] for i in group["items"]]
    items = available if body.item_ids is None else body.item_ids
    if not items or len(set(items))!=len(items) or not set(items)<=set(available):
        raise HTTPException(422,"请选择本组原图")
    if not 2<=len(body.providers)<=4:
        raise HTTPException(422,"请选择 2 至 4 个引擎")
    settings = db.get_effective_settings()
    quality = body.quality or group.get("quality") or spec.default_quality
    lines = []
    seen=set()
    for choice in body.providers:
        provider,sep,model = choice.partition("@")
        if sep and (provider!="openai_gpt" or model not in GPT_MODELS):
            raise HTTPException(422,"请选择支持的 GPT 模型")
        if provider=="openai_gpt" and not model:
            model=(settings.get("openai_image_model") or "gpt-image-2").strip()
        if not is_valid_provider_id(provider) or not get_provider(provider).is_configured(settings,spec):
            raise HTTPException(409,"引擎未配置或不支持该模板")
        if provider!="mock" and (provider,model) in seen:
            raise HTTPException(422,"不能重复提交相同付费渠道")
        unit,basis = price(provider,quality,settings,spec)
        seen.add((provider,model))
        lines.append(dict(provider=provider,model=model,label=model or provider_label(provider,settings),unit=unit,basis=basis))
    subtotal = sum(line["unit"] for line in lines)
    return dict(order=order_id,group=group["id"],items=items,quality=quality,lines=lines,
                calls=len(items)*len(lines),total=round(subtotal*len(items),6),
                full=round(subtotal*len(available),6),template=spec.id)


def estimate_race(order_id, body):
    data = calculate(order_id,body)
    now = time.monotonic()
    while quotes and (len(quotes)>=256 or next(iter(quotes.values()))[0]<now):
        quotes.pop(next(iter(quotes)))
    token = uuid.uuid4().hex
    quotes[token] = (now+300,data)
    return {**data,"quote_id":token}


def authorize_race(order_id, body):
    data = calculate(order_id,body)
    paid = any(p!="mock" for p in body.providers)
    if paid or body.quote_id:
        expiry, previous = quotes.pop(body.quote_id,(0,None))
        if expiry<time.monotonic() or previous!=data:
            raise HTTPException(409,"估价已变化、过期或使用过，请重新估价")
    if paid and body.budget_cny is None:
        raise HTTPException(422,"请填写本次生成预算")
    if body.budget_cny is not None and data["total"]>body.budget_cny:
        raise HTTPException(409,"预计生成费用超过预算，未提交任何任务")
    return data
