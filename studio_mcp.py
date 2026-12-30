"""Local MCP bridge for AI Retouch Studio (safe read-only tools — no secrets or billable auto-runs)."""
import os
import re
import httpx
from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations

mcp = FastMCP("ai-retouch-studio")
read_only = ToolAnnotations(readOnlyHint=True, destructiveHint=False, openWorldHint=False)
port = int(os.environ.get("STUDIO_PORT", "8000"))
base = f"http://127.0.0.1:{port}"


def _get(path: str) -> dict:
    response = httpx.get(f"{base}{path}", timeout=15, trust_env=False)
    response.raise_for_status()
    return response.json()


def _post(path: str, payload: dict) -> dict:
    response = httpx.post(f"{base}{path}", json=payload, timeout=15, trust_env=False)
    response.raise_for_status()
    return response.json()


@mcp.tool(annotations=read_only)
def find_templates(query: str = "") -> list[dict]:
    """Find presets by code, name, macro category, or tag."""
    data = _get("/api/templates")
    kw = query.strip().lower()
    items = data.get("items") or []
    return [
        {
            "id": t["id"],
            "code": t["code"],
            "name": t["name"],
            "macro": t.get("macro_label", ""),
            "workflow_ref": t.get("workflow_ref", ""),
            "price_cny": t.get("suggested_price_cny"),
            "ratio": t.get("default_aspect_ratio"),
            "quality": t.get("default_quality"),
            "featured": bool(t.get("featured")),
        }
        for t in items
        if not kw
        or kw in f"{t['code']} {t['name']} {t.get('macro_label','')} {t.get('workflow_ref','')}".lower()
    ][:40]


@mcp.tool(annotations=read_only)
def list_blueprints() -> list[dict]:
    """List all ComfyUI/RunningHub blueprints with node counts and linked template counts."""
    items = _get("/api/workflows").get("items") or []
    return [
        {
            "id": w["id"],
            "name": w["name"],
            "category": w["category"],
            "node_count": w["node_count"],
            "edge_count": w["edge_count"],
            "editable": bool(w.get("editable", True)),
            "linked_templates_count": w.get("linked_templates_count", 0),
        }
        for w in items
    ]


@mcp.tool(annotations=read_only)
def inspect_workflow(code: str) -> dict:
    """Check required inputs, default controls, blueprint mapping, and configured engines."""
    data = _get("/api/director/catalog")
    t = next((item for item in data["templates"] if item["code"].lower() == code.lower()), None)
    if not t:
        return {"error": "未知模板编号"}
    flow, mode = t["flow"], t["mode"]
    inputs = ["原图", "修改区蒙版"]
    if mode == "compose":
        inputs = ["商品照片", "商品保护蒙版"] if flow == "product" else ["人脸", "姿势", "服装参考（可选）", "场景参考（可选）"]
    tpl_detail = _get(f"/api/templates/{t['id']}").get("template") or {}
    return {
        "id": t["id"],
        "name": t["name"],
        "workflow_ref": tpl_detail.get("workflow_ref", ""),
        "runninghub_workflow_id": (tpl_detail.get("runninghub") or {}).get("workflow_id", ""),
        "inputs": ["主图"],
        "optional": ["姿势", "服装", "场景", "补充要求"],
        "ratio": t["ratio"],
        "quality": t["quality"],
        "keep": t["keep"],
        "effect": t["summary"],
        "advanced_inputs": inputs,
        "engines_configured": data["engines"],
    }


@mcp.tool(annotations=read_only)
def preview_blueprint_payload(workflow_id: str, template_code: str = "", seed: int = 20261230) -> dict:
    """Preview the exact RunningHub nodeInfoList payload for a blueprint and optional template override."""
    if not re.fullmatch(r"[a-zA-Z0-9_-]{2,64}", workflow_id):
        raise ValueError("非法工作流 ID")
    payload: dict = {"seed": seed}
    if template_code.strip():
        matches = find_templates(template_code.strip())
        exact = next((m for m in matches if m["code"].lower() == template_code.strip().lower()), None)
        if exact:
            payload["template_id"] = exact["id"]
    return _post(f"/api/workflows/{workflow_id}/preview-payload", payload)


@mcp.tool(annotations=read_only)
def provider_health() -> dict:
    """Check configured image engines, historical success rates, average latency, and average CNY cost."""
    dash = _get("/api/dashboard")
    analytics = _get("/api/analytics/providers")
    return {
        "default_provider": dash.get("default_provider"),
        "providers": dash.get("providers"),
        "analytics": analytics.get("items"),
    }


@mcp.tool(annotations=read_only)
def check_order_status(order_id: str) -> dict:
    """Inspect order progress, KPIs, failed jobs, and client selections without exposing file paths or keys."""
    if not re.fullmatch(r"[a-zA-Z0-9_-]{3,40}", order_id):
        raise ValueError("非法订单 ID")
    order = _get(f"/api/orders/{order_id}").get("order") or {}
    return {
        "id": order.get("id"),
        "name": order.get("name"),
        "status": order.get("status"),
        "stats": order.get("stats"),
        "groups": [
            {
                "name": g["name"],
                "template_id": g["template_id"],
                "items": len(g.get("items") or []),
            }
            for g in (order.get("groups") or [])
        ],
    }


@mcp.tool(annotations=read_only)
def system_diagnostics(limit: int = 15) -> dict:
    """Inspect sanitized provider diagnostic events and disk/cache status."""
    diag = _get(f"/api/diagnostics?limit={max(1, min(50, limit))}")
    sys_st = _get("/api/system/status")
    return {
        "recent_logs": diag.get("logs"),
        "disk_total_mb": sys_st.get("total_mb"),
        "cleanup_preview": sys_st.get("cleanup_preview"),
    }


@mcp.tool(annotations=read_only)
def recent_outputs() -> list[dict]:
    """List up to 40 local result and source IDs, sizes, and models."""
    return _get("/api/director/history")["items"]


@mcp.tool(annotations=read_only)
def check_source(image_id: str) -> dict:
    """Review local input quality and suggest framing and edits without uploading the image."""
    if not re.fullmatch(r"[a-f0-9]{32}", image_id):
        raise ValueError("非法图片编号")
    return _get("/api/director/source/" + image_id)


@mcp.tool(annotations=read_only)
def check_output(result_id: str) -> dict:
    """Review local sharpness, exposure, color, and protected pixel stats."""
    if not re.fullmatch(r"[a-f0-9]{32}", result_id):
        raise ValueError("非法成片编号")
    return _get("/api/director/result/" + result_id)["qa"]


if __name__ == "__main__":
    mcp.run(transport="stdio")
