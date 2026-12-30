from __future__ import annotations

import re
import time
from typing import Any, Dict, List, Tuple

import httpx

from .database import db
from .providers.custom_api import find_custom_channel

_HTTP_STATUS_RE = re.compile(r"\bHTTP\s+(\d{3})\b", re.IGNORECASE)

ERROR_ADVICE: Dict[str, str] = {
    "auth_failed": "鉴权失败，请检查 API Key 是否有效、余额或通道权限。",
    "rate_limited": "触发限流或额度不足，请稍后重试或检查账户余额。",
    "bad_request": "请求参数不被当前模型/通道接受，请核对模型版本、画幅或分辨率。",
    "model_not_found": "模型 ID 或端点不存在，请核对模型名称或点击测试连通性。",
    "safety_blocked": "被上游安全策略拦截，请调整提示词或检查原图内容。",
    "timeout": "上游响应超时，请先核对云端任务记录，避免重复扣费。",
    "network_error": "无法连接上游服务，请检查 Base URL、代理与网络。",
    "unconfigured": "尚未配置密钥或工作流 ID，请在「引擎与设置」完成配置。",
    "workflow_error": "云端工作流节点执行失败，请检查 RunningHub 工作流绑定。",
    "unknown": "请求未完成，请核对云端记录、模型及网络。未自动重试。",
}


def classify_error(exc: Exception) -> Tuple[str, int]:
    """Return a sanitized (error_category, http_status) tuple without exposing raw upstream text."""
    text = f"{type(exc).__name__} {exc}".lower()
    http_status = 0
    m = _HTTP_STATUS_RE.search(text)
    if m:
        try:
            http_status = int(m.group(1))
        except ValueError:
            http_status = 0

    if "未配置" in text or "未绑定" in text or "not configured" in text:
        return "unconfigured", http_status
    if http_status in (401, 403) or "authenticationerror" in text or "key status is not active" in text:
        return "auth_failed", http_status or 401
    if http_status == 429 or "rate limit" in text or "quota" in text:
        return "rate_limited", http_status or 429
    if http_status == 404 or "model_not_found" in text or "not found" in text:
        return "model_not_found", http_status or 404
    if "safety" in text or "prohibited" in text or "content_policy" in text or "安全策略" in text:
        return "safety_blocked", http_status
    if "timeout" in text or "超时" in text:
        return "timeout", http_status
    if any(k in text for k in ("connecterror", "connection", "dns", "ssl", "network")):
        return "network_error", http_status
    if http_status in (400, 422):
        return "bad_request", http_status
    if "runninghub" in text and "失败" in text:
        return "workflow_error", http_status
    return "unknown", http_status


def record_event(
    *,
    provider: str,
    model: str = "",
    stage: str = "render",
    ok: bool,
    http_status: int = 0,
    error_category: str = "",
    latency_ms: int = 0,
    summary: str = "",
) -> Dict[str, Any]:
    safe_summary = summary or ("成功" if ok else ERROR_ADVICE.get(error_category or "unknown", ERROR_ADVICE["unknown"]))
    return db.add_diagnostic_log(
        provider=provider,
        model=model,
        stage=stage,
        ok=ok,
        http_status=http_status,
        error_category=error_category,
        latency_ms=latency_ms,
        summary=safe_summary[:180],
    )


def friendly_message(category: str, http_status: int = 0) -> str:
    base = ERROR_ADVICE.get(category, ERROR_ADVICE["unknown"])
    return f"{base}（代码：{category}{' / HTTP ' + str(http_status) if http_status else ''}）"


async def test_provider_connectivity(provider_id: str, settings: Dict[str, str]) -> Dict[str, Any]:
    """Non-destructive connectivity probe (no billable image generation)."""
    t0 = time.perf_counter()
    if provider_id == "mock":
        return _finish_test(provider_id, "mock", True, 200, "", 0, "本地演示引擎就绪（零成本）", [])

    custom_id = provider_id.split(":", 1)[1] if provider_id.startswith("custom:") else None
    if provider_id == "custom_api" or custom_id:
        ch = find_custom_channel(settings, custom_id)
        if not ch or not ch["api_key"] or not ch["base_url"] or not ch["model"]:
            return _finish_test(provider_id, "", False, 0, "unconfigured", 0, "渠道配置不完整，请填写 Base URL、Key 和模型 ID", [])
        proto = ch["protocol"]
        if proto == "gemini":
            return await _probe_gemini(provider_id, ch["base_url"], ch["api_key"], ch["model"], t0)
        if proto == "dashscope":
            return await _probe_dashscope(provider_id, ch["base_url"], ch["api_key"], ch["model"], t0)
        return await _probe_openai_compat(provider_id, ch["base_url"], ch["api_key"], ch["model"], t0)

    if provider_id == "openai_gpt":
        key = settings.get("openai_api_key", "").strip()
        if not key:
            return _finish_test(provider_id, "", False, 0, "unconfigured", 0, "未配置 OpenAI API Key", [])
        return await _probe_openai_compat(
            provider_id,
            settings.get("openai_base_url") or "https://api.openai.com/v1",
            key,
            settings.get("openai_image_model") or "gpt-image-2",
            t0,
        )

    if provider_id == "gemini":
        key = settings.get("gemini_api_key", "").strip()
        if not key:
            return _finish_test(provider_id, "", False, 0, "unconfigured", 0, "未配置 Gemini API Key", [])
        return await _probe_gemini(
            provider_id,
            settings.get("gemini_base_url") or "https://generativelanguage.googleapis.com/v1beta",
            key,
            settings.get("gemini_image_model") or "gemini-3.1-flash-image",
            t0,
        )

    if provider_id == "qwen_wan":
        key = settings.get("dashscope_api_key", "").strip()
        if not key:
            return _finish_test(provider_id, "", False, 0, "unconfigured", 0, "未配置阿里百炼 API Key", [])
        return await _probe_dashscope(
            provider_id,
            settings.get("dashscope_base_url") or "https://dashscope.aliyuncs.com/api/v1",
            key,
            settings.get("dashscope_image_model") or "qwen-image-edit-max",
            t0,
        )

    if provider_id == "seedream":
        key = settings.get("ark_api_key", "").strip()
        if not key:
            return _finish_test(provider_id, "", False, 0, "unconfigured", 0, "未配置 Ark API Key", [])
        base = (settings.get("ark_base_url") or "https://ark.cn-beijing.volces.com/api/v3").rstrip("/")
        model = settings.get("seedream_model") or "doubao-seedream-5-5-261028"
        return await _probe_openai_compat(provider_id, base, key, model, t0)

    if provider_id == "flux_fal":
        key = settings.get("fal_key", "").strip()
        if not key:
            return _finish_test(provider_id, "", False, 0, "unconfigured", 0, "未配置 FAL_KEY", [])
        base = (settings.get("fal_queue_base_url") or "https://queue.fal.run").rstrip("/")
        ep = (settings.get("fal_flux_endpoint") or "blackforestlabs/flux-3.1/edit-image").strip("/")
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(12.0, connect=8.0)) as client:
                # Non-billable OPTIONS/GET probe on queue host
                resp = await client.get(f"{base}/{ep}/requests/healthcheck/status", headers={"Authorization": f"Key {key}"})
            ms = int((time.perf_counter() - t0) * 1000)
            if resp.status_code in (401, 403):
                return _finish_test(provider_id, ep, False, resp.status_code, "auth_failed", ms, "fal.ai 鉴权失败，请检查 FAL_KEY", [])
            if resp.status_code < 500:
                return _finish_test(provider_id, ep, True, resp.status_code, "", ms, f"fal.ai 队列可达且 Key 未被拒（HTTP {resp.status_code}）", [ep])
            return _finish_test(provider_id, ep, False, resp.status_code, "unknown", ms, f"fal.ai 服务返回异常 HTTP {resp.status_code}", [])
        except Exception as exc:
            cat, st = classify_error(exc)
            ms = int((time.perf_counter() - t0) * 1000)
            return _finish_test(provider_id, ep, False, st, cat, ms, friendly_message(cat, st), [])

    if provider_id == "runninghub":
        key = settings.get("runninghub_api_key", "").strip()
        if not key:
            return _finish_test(provider_id, "", False, 0, "unconfigured", 0, "未配置 RunningHub API Key", [])
        base = (settings.get("runninghub_base_url") or "https://www.runninghub.cn").rstrip("/")
        wf_id = settings.get("runninghub_default_workflow_id", "").strip()
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(12.0, connect=8.0)) as client:
                resp = await client.post(
                    f"{base}/uc/openapi/accountStatus",
                    headers={"Content-Type": "application/json"},
                    json={"apikey": key},
                )
            ms = int((time.perf_counter() - t0) * 1000)
            if resp.status_code in (401, 403):
                return _finish_test(provider_id, wf_id, False, resp.status_code, "auth_failed", ms, "RunningHub 鉴权失败", [])
            data = resp.json() if resp.headers.get("content-type", "").startswith("application/json") else {}
            if resp.status_code < 400 and data.get("code") == 0:
                note = "RunningHub 连接与账户鉴权正常"
                if not wf_id:
                    note += "（提示：尚未填默认工作流 ID）"
                return _finish_test(provider_id, wf_id, True, resp.status_code, "", ms, note, [])
            if resp.status_code < 400 and data.get("code") is not None:
                return _finish_test(provider_id, wf_id, False, resp.status_code, "auth_failed", ms, "RunningHub Key 校验未通过", [])
            return _finish_test(provider_id, wf_id, False, resp.status_code, "unknown", ms, f"RunningHub 探测返回 HTTP {resp.status_code}", [])
        except Exception as exc:
            cat, st = classify_error(exc)
            ms = int((time.perf_counter() - t0) * 1000)
            return _finish_test(provider_id, wf_id, False, st, cat, ms, friendly_message(cat, st), [])

    return _finish_test(provider_id, "", False, 0, "unknown", 0, "未知通道 ID", [])


async def _probe_openai_compat(provider_id: str, base_url: str, api_key: str, target_model: str, t0: float) -> Dict[str, Any]:
    url = f"{base_url.rstrip('/')}/models"
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(12.0, connect=8.0), follow_redirects=True) as client:
            resp = await client.get(url, headers={"Authorization": f"Bearer {api_key}"})
        ms = int((time.perf_counter() - t0) * 1000)
        if resp.status_code in (401, 403):
            return _finish_test(provider_id, target_model, False, resp.status_code, "auth_failed", ms, "鉴权失败，请检查 Key 状态与权限", [])
        if resp.status_code == 404:
            # Some gateways don't implement /models even though /images works
            return _finish_test(provider_id, target_model, True, 404, "", ms, "主机可达（该通道未开放 /models 列表接口，出图时以实测为准）", [])
        if resp.status_code >= 400:
            cat = "rate_limited" if resp.status_code == 429 else "unknown"
            return _finish_test(provider_id, target_model, False, resp.status_code, cat, ms, friendly_message(cat, resp.status_code), [])
        models: List[str] = []
        try:
            body = resp.json()
            for item in body.get("data") or []:
                if isinstance(item, dict) and item.get("id"):
                    models.append(str(item["id"]))
        except ValueError:
            pass
        found = any(m == target_model for m in models) if models else None
        image_models = [m for m in models if any(k in m.lower() for k in ("image", "flux", "seedream", "banana", "qwen", "wan", "kling", "dall"))][:12]
        if found is False and models:
            msg = f"接口连通（{len(models)} 个模型），但未在列表中找到当前模型 {target_model}，请确认拼写或中转是否支持"
        elif found:
            msg = f"连通成功且已确认包含模型 {target_model}"
        else:
            msg = f"连通成功（HTTP {resp.status_code}）"
        return _finish_test(provider_id, target_model, True, resp.status_code, "", ms, msg, image_models or models[:12])
    except Exception as exc:
        cat, st = classify_error(exc)
        ms = int((time.perf_counter() - t0) * 1000)
        return _finish_test(provider_id, target_model, False, st, cat, ms, friendly_message(cat, st), [])


async def _probe_gemini(provider_id: str, base_url: str, api_key: str, target_model: str, t0: float) -> Dict[str, Any]:
    url = f"{base_url.rstrip('/')}/models"
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(12.0, connect=8.0), follow_redirects=True) as client:
            resp = await client.get(url, headers={"x-goog-api-key": api_key})
        ms = int((time.perf_counter() - t0) * 1000)
        if resp.status_code in (401, 403):
            return _finish_test(provider_id, target_model, False, resp.status_code, "auth_failed", ms, "Gemini 鉴权失败，请检查 Key 或地区/代理", [])
        if resp.status_code >= 400:
            cat = "rate_limited" if resp.status_code == 429 else "unknown"
            return _finish_test(provider_id, target_model, False, resp.status_code, cat, ms, friendly_message(cat, resp.status_code), [])
        models: List[str] = []
        try:
            body = resp.json()
            for item in body.get("models") or []:
                name = str(item.get("name") or "").replace("models/", "")
                if name:
                    models.append(name)
        except ValueError:
            pass
        image_models = [m for m in models if any(k in m.lower() for k in ("image", "banana", "imagen"))][:12]
        found = target_model.replace("models/", "") in models if models else None
        msg = (
            f"连通成功且已找到模型 {target_model}"
            if found
            else (f"接口连通，但列表中未见 {target_model}，可参考下方可用模型" if found is False else "Gemini 接口连通成功")
        )
        return _finish_test(provider_id, target_model, True, resp.status_code, "", ms, msg, image_models or models[:12])
    except Exception as exc:
        cat, st = classify_error(exc)
        ms = int((time.perf_counter() - t0) * 1000)
        return _finish_test(provider_id, target_model, False, st, cat, ms, friendly_message(cat, st), [])


async def _probe_dashscope(provider_id: str, base_url: str, api_key: str, target_model: str, t0: float) -> Dict[str, Any]:
    # Lightweight auth probe against non-existent task ID (zero billing, checks auth + reachability)
    url = f"{base_url.rstrip('/')}/tasks/healthcheck-nonexistent"
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(12.0, connect=8.0), follow_redirects=True) as client:
            resp = await client.get(url, headers={"Authorization": f"Bearer {api_key}"})
        ms = int((time.perf_counter() - t0) * 1000)
        if resp.status_code in (401, 403):
            return _finish_test(provider_id, target_model, False, resp.status_code, "auth_failed", ms, "阿里百炼鉴权失败，请检查 DASHSCOPE_API_KEY", [])
        if resp.status_code < 500:
            return _finish_test(provider_id, target_model, True, resp.status_code, "", ms, f"阿里百炼连通正常（HTTP {resp.status_code}）", [target_model])
        return _finish_test(provider_id, target_model, False, resp.status_code, "unknown", ms, f"阿里百炼异常 HTTP {resp.status_code}", [])
    except Exception as exc:
        cat, st = classify_error(exc)
        ms = int((time.perf_counter() - t0) * 1000)
        return _finish_test(provider_id, target_model, False, st, cat, ms, friendly_message(cat, st), [])


def _finish_test(
    provider_id: str,
    model: str,
    ok: bool,
    http_status: int,
    error_category: str,
    latency_ms: int,
    message: str,
    sample_models: List[str],
) -> Dict[str, Any]:
    record_event(
        provider=provider_id,
        model=model,
        stage="test",
        ok=ok,
        http_status=http_status,
        error_category=error_category,
        latency_ms=latency_ms,
        summary=message,
    )
    return {
        "ok": ok,
        "provider": provider_id,
        "model": model,
        "http_status": http_status,
        "error_category": error_category,
        "latency_ms": latency_ms,
        "message": message,
        "sample_models": sample_models,
    }
