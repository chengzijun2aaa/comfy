from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

from .config import BASE_DIR
from .control_graphs import META

WORKFLOWS_DIR = BASE_DIR / "workflows"
SAFE_WF_ID_RE = re.compile(r"^[a-zA-Z0-9_-]{2,64}$")

# Friendly metadata for built-in ComfyUI hybrid blueprints
BUILTIN_WORKFLOW_META: Dict[str, Dict[str, Any]] = {
    **META,
    "wf_01_hybrid_portrait_relight": {
        "name": "人像写实重打光 + 毛孔回贴流",
        "category": "人像精修 / 商业IP",
        "engine": "RunningHub ComfyUI",
        "summary": "原图 → 人脸/五官保护蒙版 → IC-Light 物理重打光 → SRPO 皮肤毛孔重建 → 原图眼神光/五官软蒙版回贴 → 电影调色收尾",
        "required_nodes": [
            "ComfyUI-IC-Light",
            "ComfyUI-Impact-Pack",
            "ComfyUI_LayerStyle",
            "ComfyUI-Detail-Daemon",
        ],
    },
    "wf_02_cosplay_vfx_2stage": {
        "name": "COS 二阶段破壁特效流",
        "category": "COS与二次元",
        "engine": "RunningHub ComfyUI",
        "summary": "COS原图 + 场景参考图 → 一阶段电影场景/法术粒子重绘 → 二阶段锁脸与假发发丝高光精修 → 环境色溢光影融合 → 高清放大",
        "required_nodes": [
            "ComfyUI_RH_OpenAPI / FLUX Kontext",
            "ComfyUI-IC-Light",
            "ComfyUI-Impact-Pack",
            "ComfyUI_LayerStyle",
            "ComfyUI-SeedVR2_VideoUpscaler",
        ],
    },
    "wf_03_ecom_logo_lock": {
        "name": "电商商品 Logo 绝对锁定精修流",
        "category": "电商商拍 / 餐饮门店",
        "engine": "RunningHub ComfyUI",
        "summary": "商品原图 + 场景参考图 → RMBG/BiRefNet 抠图锁字 → 商业场景光影重绘 → 接触阴影合成 → 原图 Logo/文字 100% 像素回贴",
        "required_nodes": [
            "ComfyUI-RMBG / BiRefNet",
            "ComfyUI-IC-Light",
            "ComfyUI_LayerStyle",
            "ComfyUI-SUPIR / SeedVR2",
        ],
    },
    "wf_04_scene_atmosphere_vfx": {
        "name": "场景氛围造梦特效流",
        "category": "场景特效 / 节日爆款",
        "engine": "RunningHub ComfyUI",
        "summary": "原图 → 深度/轮廓结构锁定 → 天气粒子与氛围重绘（雪/极光/暴雨霓虹/烟花）→ IC-Light 边缘色溢 → 光学胶片调色",
        "required_nodes": [
            "comfyui_controlnet_aux (Depth)",
            "ComfyUI-IC-Light",
            "ComfyUI_LayerStyle",
            "ComfyUI-Detail-Daemon",
        ],
    },
}


def parse_comfy_api_graph(graph: Dict[str, Any]) -> Dict[str, Any]:
    """Parse a ComfyUI API-format JSON dict into visual nodes, edges, and auto-detected bindings."""
    nodes: List[Dict[str, Any]] = []
    edges: List[Dict[str, str]] = []
    bindings: List[Dict[str, Any]] = []
    load_image_count = 0
    positive_seen = False

    for node_id, payload in graph.items():
        if not isinstance(payload, dict) or "class_type" not in payload:
            continue
        class_type = str(payload.get("class_type", "Unknown"))
        inputs = payload.get("inputs") or {}
        meta = payload.get("_meta") or {}
        title = str(meta.get("title") or class_type)

        # Group color role for visual graph
        cls_low = class_type.lower()
        if "loadimage" in cls_low:
            role = "input"
        elif "saveimage" in cls_low or "preview" in cls_low:
            role = "output"
        elif "mask" in cls_low or "rmbg" in cls_low or "seg" in cls_low or "depth" in cls_low or "blend" in cls_low or "layer" in cls_low:
            role = "mask"
        elif "iclight" in cls_low or "relight" in cls_low or "upscale" in cls_low or "supir" in cls_low or "seedvr" in cls_low or "detail" in cls_low:
            role = "vfx"
        elif "cliptext" in cls_low or "prompt" in cls_low:
            role = "prompt"
        else:
            role = "core"

        scalar_params: Dict[str, Any] = {}
        for k, v in inputs.items():
            if isinstance(v, list) and len(v) == 2 and isinstance(v[0], (str, int)):
                edges.append({"from": str(v[0]), "to": str(node_id), "label": str(k)})
            else:
                scalar_params[k] = v

        # Auto-detect RunningHub nodeInfoList bindings
        if "loadimage" in cls_low and "image" in inputs:
            load_image_count += 1
            src = "input_image" if load_image_count == 1 else "ref_image"
            bindings.append({"node_id": str(node_id), "field_name": "image", "source": src})
        elif ("cliptextencode" in cls_low or "prompt" in cls_low) and "text" in inputs and isinstance(inputs["text"], str):
            is_neg = "negative" in title.lower() or "负向" in title or positive_seen
            src = "negative_prompt" if is_neg else "prompt"
            if src == "prompt":
                positive_seen = True
            bindings.append({"node_id": str(node_id), "field_name": "text", "source": src})
        elif "ksampler" in cls_low and "seed" in inputs and not isinstance(inputs["seed"], list):
            bindings.append({"node_id": str(node_id), "field_name": "seed", "source": "seed"})

        nodes.append(
            {
                "id": str(node_id),
                "class_type": class_type,
                "title": title,
                "role": role,
                "params": scalar_params,
            }
        )

    # Topological level assignment for clean left-to-right rendering
    node_ids = {n["id"] for n in nodes}
    incoming: Dict[str, List[str]] = {nid: [] for nid in node_ids}
    outgoing: Dict[str, List[str]] = {nid: [] for nid in node_ids}
    for e in edges:
        if e["from"] in node_ids and e["to"] in node_ids:
            incoming[e["to"]].append(e["from"])
            outgoing[e["from"]].append(e["to"])

    level: Dict[str, int] = {nid: 0 for nid in node_ids}
    for _ in range(len(node_ids) + 1):
        changed = False
        for nid in node_ids:
            if incoming[nid]:
                new_lv = max(level[p] + 1 for p in incoming[nid])
                if new_lv > level[nid]:
                    level[nid] = new_lv
                    changed = True
        if not changed:
            break
    for n in nodes:
        n["level"] = level.get(n["id"], 0)
    nodes.sort(key=lambda n: (n["level"], int(n["id"]) if n["id"].isdigit() else 999, n["id"]))

    return {
        "nodes": nodes,
        "edges": edges,
        "auto_bindings": bindings,
        "node_count": len(nodes),
        "edge_count": len(edges),
    }


def list_workflows() -> List[Dict[str, Any]]:
    WORKFLOWS_DIR.mkdir(parents=True, exist_ok=True)
    result: List[Dict[str, Any]] = []
    for path in sorted(WORKFLOWS_DIR.glob("*.json")):
        wf_id = path.stem
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            continue
        parsed = parse_comfy_api_graph(raw)
        if wf_id in META:
            parsed["auto_bindings"] = []
        meta = BUILTIN_WORKFLOW_META.get(wf_id, {})
        result.append(
            {
                "id": wf_id,
                "name": meta.get("name", wf_id),
                "category": meta.get("category", "自定义工作流"),
                "engine": meta.get("engine", "ComfyUI API"),
                "summary": meta.get("summary", "从 ComfyUI / RunningHub 导出的 API 工作流"),
                "required_nodes": meta.get("required_nodes", []),
                "filename": path.name,
                "builtin": wf_id in BUILTIN_WORKFLOW_META,
                **parsed,
            }
        )
    return result


def get_workflow_detail(wf_id: str) -> Optional[Dict[str, Any]]:
    if not SAFE_WF_ID_RE.match(wf_id):
        return None
    path = WORKFLOWS_DIR / f"{wf_id}.json"
    if not path.is_file():
        return None
    raw = json.loads(path.read_text(encoding="utf-8"))
    parsed = parse_comfy_api_graph(raw)
    if wf_id in META:
        parsed["auto_bindings"] = []
    meta = BUILTIN_WORKFLOW_META.get(wf_id, {})
    return {
        "id": wf_id,
        "name": meta.get("name", wf_id),
        "category": meta.get("category", "自定义工作流"),
        "engine": meta.get("engine", "ComfyUI API"),
        "summary": meta.get("summary", "从 ComfyUI / RunningHub 导出的 API 工作流"),
        "required_nodes": meta.get("required_nodes", []),
        "filename": path.name,
        "raw_json": raw,
        **parsed,
    }


def save_workflow_json(wf_id: str, raw_content: str) -> Dict[str, Any]:
    if wf_id in META:
        raise ValueError("请使用其他 ID，避免覆盖自由创作的内置节点图")
    if not SAFE_WF_ID_RE.match(wf_id):
        raise ValueError("工作流 ID 只能包含字母、数字、下划线、短横线（2-64位）")
    data = json.loads(raw_content)
    if not isinstance(data, dict) or not any(isinstance(v, dict) and "class_type" in v for v in data.values()):
        raise ValueError("不是有效的 ComfyUI API JSON（需包含 class_type 节点结构，请在 ComfyUI 选择 Save (API Format) 导出）")
    WORKFLOWS_DIR.mkdir(parents=True, exist_ok=True)
    path = WORKFLOWS_DIR / f"{wf_id}.json"
    path.resolve().relative_to(WORKFLOWS_DIR.resolve())
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return get_workflow_detail(wf_id)  # type: ignore[return-value]


def delete_workflow(wf_id: str) -> bool:
    if wf_id in META:
        return False
    if not SAFE_WF_ID_RE.match(wf_id):
        return False
    path = WORKFLOWS_DIR / f"{wf_id}.json"
    if not path.is_file():
        return False
    path.unlink()
    return True
