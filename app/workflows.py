from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .config import WORKSPACE
from .control_graphs import META

WORKFLOWS_DIR = WORKSPACE / "workflows"
WORKFLOWS_META_DIR = WORKFLOWS_DIR / "_meta"
SAFE_WF_ID_RE = re.compile(r"^[a-zA-Z0-9_-]{2,64}$")
ALLOWED_BINDING_SOURCES = (
    "input_image",
    "ref_image",
    "prompt",
    "negative_prompt",
    "seed",
    "aspect_ratio",
    "literal",
)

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
    "wf_05_white_studio_clean": {
        "name": "纯白无影墙 / 证件照棚拍流",
        "category": "白棚写真 / 职业形象",
        "engine": "RunningHub ComfyUI",
        "summary": "发丝级 BiRefNet-Portrait 抠图 → 高调蝴蝶柔光 → 低重绘保骨相与领口 → 中性白平衡校准（不发灰不偏黄）",
        "required_nodes": [
            "ComfyUI-RMBG (BiRefNet-Portrait)",
            "ComfyUI-IC-Light",
            "ComfyUI-Impact-Pack",
            "ComfyUI_LayerStyle",
        ],
    },
    "wf_06_film_editorial_grade": {
        "name": "胶片颗粒 / 复古直闪调色流",
        "category": "胶片氛围 / 街拍旅拍",
        "engine": "RunningHub ComfyUI",
        "summary": "直闪/夕阳光影塑形 → 轻重绘保街景文字与真容 → 五官眼神光回贴 → 35mm LUT + Halation 光晕 + 银盐颗粒",
        "required_nodes": [
            "ComfyUI-IC-Light",
            "ComfyUI-Impact-Pack",
            "ComfyUI_LayerStyle",
            "FilmLUTAndGrain",
        ],
    },
    "wf_07_pet_fur_detail": {
        "name": "萌宠毛发 / 眼神光精修流",
        "category": "萌宠专区",
        "engine": "RunningHub ComfyUI",
        "summary": "BiRefNet-Animal 胡须绒毛抠图 → 瞳色/花纹/胡须绝对保护 → 毛发根根锐化与奶油柔化背景（绝不套用人脸节点）",
        "required_nodes": [
            "ComfyUI-RMBG (BiRefNet-Animal)",
            "ComfyUI_LayerStyle",
            "Detail-Daemon / FurEnhancer",
        ],
    },
    "wf_08_food_interior_polish": {
        "name": "美食食欲 / 空间采光翻新流",
        "category": "餐饮美食 / 民宿空间",
        "engine": "RunningHub ComfyUI",
        "summary": "横平竖直透视校正 → 自然窗光与食欲高光重塑 → 低重绘严锁食材与户型 → 材质微对比增强",
        "required_nodes": [
            "PerspectiveLineFix",
            "ComfyUI-IC-Light",
            "ComfyUI-Detail-Daemon",
        ],
    },
}


def _meta_path(wf_id: str) -> Path:
    return WORKFLOWS_META_DIR / f"{wf_id}.json"


def _load_meta(wf_id: str) -> Dict[str, Any]:
    path = _meta_path(wf_id)
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_meta(wf_id: str, meta: Dict[str, Any]) -> None:
    WORKFLOWS_META_DIR.mkdir(parents=True, exist_ok=True)
    meta["updated_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    _meta_path(wf_id).write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")


def _normalize_bindings(bindings: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    seen = set()
    for b in bindings:
        if not isinstance(b, dict):
            continue
        nid = str(b.get("node_id") or "").strip()
        fname = str(b.get("field_name") or "").strip()
        src = str(b.get("source") or "literal").strip()
        if not nid or not fname:
            continue
        if src not in ALLOWED_BINDING_SOURCES:
            src = "literal"
        key = (nid, fname)
        if key in seen:
            continue
        seen.add(key)
        entry: Dict[str, Any] = {"node_id": nid, "field_name": fname, "source": src}
        if src == "literal":
            entry["literal_value"] = b.get("literal_value")
        out.append(entry)
    return out


def validate_comfy_graph(graph: Dict[str, Any]) -> Tuple[List[str], List[str]]:
    """Return (errors, warnings) for a ComfyUI API JSON dict."""
    errors: List[str] = []
    warnings: List[str] = []
    if not isinstance(graph, dict) or not any(isinstance(v, dict) and "class_type" in v for v in graph.values()):
        return ["不是有效的 ComfyUI API JSON（需包含 class_type 节点结构，请在 ComfyUI 选择 Save (API Format) 导出）"], []

    node_ids = {str(k) for k, v in graph.items() if isinstance(v, dict) and "class_type" in v}
    deps: Dict[str, List[str]] = {nid: [] for nid in node_ids}
    for nid, payload in graph.items():
        if not isinstance(payload, dict) or "class_type" not in payload:
            continue
        inputs = payload.get("inputs") or {}
        if not isinstance(inputs, dict):
            errors.append(f"节点 #{nid} 的 inputs 必须是对象")
            continue
        for field_name, val in inputs.items():
            if isinstance(val, list) and len(val) == 2 and isinstance(val[0], (str, int)):
                src_id = str(val[0])
                if src_id not in node_ids:
                    warnings.append(f"节点 #{nid}.{field_name} 引用了不存在的上游节点 #{src_id}")
                else:
                    deps[str(nid)].append(src_id)

    # Cycle detection (DFS 3-color)
    state: Dict[str, int] = {}

    def has_cycle(u: str) -> bool:
        st = state.get(u, 0)
        if st == 1:
            return True
        if st == 2:
            return False
        state[u] = 1
        for v in deps.get(u, []):
            if has_cycle(v):
                return True
        state[u] = 2
        return False

    for nid in node_ids:
        if has_cycle(nid):
            errors.append("工作流连线存在循环引用（DAG 不能成环），请断开环路后再保存")
            break
    return errors, warnings


def parse_comfy_api_graph(graph: Dict[str, Any]) -> Dict[str, Any]:
    """Parse a ComfyUI API-format JSON dict into visual nodes, edges, and auto-detected bindings."""
    nodes: List[Dict[str, Any]] = []
    edges: List[Dict[str, Any]] = []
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

        cls_low = class_type.lower()
        if "loadimage" in cls_low:
            role = "input"
        elif "saveimage" in cls_low or "preview" in cls_low:
            role = "output"
        elif any(k in cls_low for k in ("mask", "rmbg", "seg", "depth", "blend", "layer")):
            role = "mask"
        elif any(k in cls_low for k in ("iclight", "relight", "upscale", "supir", "seedvr", "detail")):
            role = "vfx"
        elif "cliptext" in cls_low or "prompt" in cls_low:
            role = "prompt"
        else:
            role = "core"

        scalar_params: Dict[str, Any] = {}
        links: Dict[str, List[Any]] = {}
        for k, v in inputs.items():
            if isinstance(v, list) and len(v) == 2 and isinstance(v[0], (str, int)):
                edges.append({"from": str(v[0]), "to": str(node_id), "label": str(k), "slot": int(v[1]) if isinstance(v[1], int) else 0})
                links[str(k)] = [str(v[0]), int(v[1]) if isinstance(v[1], int) else 0]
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
                "links": links,
            }
        )

    node_ids = {n["id"] for n in nodes}
    incoming: Dict[str, List[str]] = {nid: [] for nid in node_ids}
    for e in edges:
        if e["from"] in node_ids and e["to"] in node_ids:
            incoming[e["to"]].append(e["from"])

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


def _enrich_workflow(wf_id: str, path: Path, raw: Dict[str, Any], include_raw: bool = False) -> Dict[str, Any]:
    parsed = parse_comfy_api_graph(raw)
    if wf_id in META:
        parsed["auto_bindings"] = []
    builtin_meta = BUILTIN_WORKFLOW_META.get(wf_id, {})
    sidecar = _load_meta(wf_id)
    has_custom_bindings = isinstance(sidecar.get("bindings"), list) and len(sidecar["bindings"]) > 0
    effective_bindings = (
        _normalize_bindings(sidecar["bindings"]) if has_custom_bindings else parsed["auto_bindings"]
    )
    if wf_id in META:
        effective_bindings = []

    out: Dict[str, Any] = {
        "id": wf_id,
        "name": sidecar.get("name") or builtin_meta.get("name", wf_id),
        "category": sidecar.get("category") or builtin_meta.get("category", "自定义工作流"),
        "engine": builtin_meta.get("engine", "RunningHub ComfyUI"),
        "summary": sidecar.get("summary") or builtin_meta.get("summary", "可编辑的 ComfyUI / RunningHub API 节点图"),
        "required_nodes": builtin_meta.get("required_nodes", []),
        "filename": path.name,
        "builtin": wf_id in BUILTIN_WORKFLOW_META,
        "protected_graph": wf_id in META,
        "editable": wf_id not in META,
        "has_custom_bindings": has_custom_bindings,
        "effective_bindings": effective_bindings,
        "updated_at": sidecar.get("updated_at", ""),
        **parsed,
    }
    if include_raw:
        out["raw_json"] = raw
    return out


def list_workflows() -> List[Dict[str, Any]]:
    WORKFLOWS_DIR.mkdir(parents=True, exist_ok=True)
    result: List[Dict[str, Any]] = []
    for path in sorted(WORKFLOWS_DIR.glob("*.json")):
        wf_id = path.stem
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            continue
        result.append(_enrich_workflow(wf_id, path, raw, include_raw=False))
    return result


def get_workflow_detail(wf_id: str) -> Optional[Dict[str, Any]]:
    if not SAFE_WF_ID_RE.match(wf_id):
        return None
    path = WORKFLOWS_DIR / f"{wf_id}.json"
    if not path.is_file():
        return None
    raw = json.loads(path.read_text(encoding="utf-8"))
    return _enrich_workflow(wf_id, path, raw, include_raw=True)


def get_effective_bindings(wf_id: str) -> List[Dict[str, Any]]:
    """Return active nodeInfoList binding rules (custom sidecar > auto-detected) for execution."""
    if not wf_id or wf_id in META:
        return []
    detail = get_workflow_detail(wf_id)
    if not detail:
        return []
    return list(detail.get("effective_bindings") or [])


def build_node_info_list(
    bindings: List[Dict[str, Any]],
    *,
    input_name: str = "uploaded_input.png",
    ref_name: str = "uploaded_ref.png",
    prompt: str = "sample retouch prompt",
    negative_prompt: str = "avoid waxy skin",
    seed: int = 123456,
    aspect_ratio: str = "3:4",
) -> List[Dict[str, Any]]:
    node_info: List[Dict[str, Any]] = []
    for b in bindings:
        src = b.get("source", "literal")
        if src == "input_image":
            val: Any = input_name
        elif src == "ref_image":
            if not ref_name:
                continue
            val = ref_name
        elif src == "prompt":
            val = prompt
        elif src == "negative_prompt":
            val = negative_prompt
        elif src == "seed":
            val = seed
        elif src == "aspect_ratio":
            val = aspect_ratio
        else:
            val = b.get("literal_value")
        node_info.append(
            {
                "nodeId": str(b["node_id"]),
                "fieldName": str(b["field_name"]),
                "fieldValue": val,
            }
        )
    return node_info


def preview_node_info_list(
    wf_id: str,
    *,
    prompt: str = "自然柔光棚拍，保留真实毛孔与五官",
    negative_prompt: str = "避免假面磨皮、畸变手指",
    seed: int = 20261230,
    aspect_ratio: str = "3:4",
) -> Dict[str, Any]:
    detail = get_workflow_detail(wf_id)
    if not detail:
        raise ValueError("工作流不存在")
    bindings = detail.get("effective_bindings") or []
    payload = build_node_info_list(
        bindings,
        prompt=prompt,
        negative_prompt=negative_prompt,
        seed=seed,
        aspect_ratio=aspect_ratio,
    )
    return {
        "workflow_id": wf_id,
        "has_custom_bindings": detail["has_custom_bindings"],
        "bindings": bindings,
        "nodeInfoList": payload,
    }


def save_workflow_json(wf_id: str, raw_content: str) -> Dict[str, Any]:
    if wf_id in META:
        raise ValueError("请使用其他 ID，避免覆盖自由创作的内置节点图（可点击「另存为副本」）")
    if not SAFE_WF_ID_RE.match(wf_id):
        raise ValueError("工作流 ID 只能包含字母、数字、下划线、短横线（2-64位）")
    data = json.loads(raw_content)
    errors, warnings = validate_comfy_graph(data)
    if errors:
        raise ValueError("；".join(errors))
    WORKFLOWS_DIR.mkdir(parents=True, exist_ok=True)
    path = WORKFLOWS_DIR / f"{wf_id}.json"
    path.resolve().relative_to(WORKFLOWS_DIR.resolve())
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    sidecar = _load_meta(wf_id)
    _save_meta(wf_id, sidecar)
    detail = get_workflow_detail(wf_id)
    assert detail is not None
    detail["warnings"] = warnings
    return detail


def update_workflow_full(
    wf_id: str,
    *,
    raw_json: Optional[Dict[str, Any] | str] = None,
    bindings: Optional[List[Dict[str, Any]]] = None,
    name: Optional[str] = None,
    summary: Optional[str] = None,
) -> Dict[str, Any]:
    if wf_id in META:
        raise ValueError("自由创作内置节点图不可直接覆写，请先点击「另存为副本」再修改")
    if not SAFE_WF_ID_RE.match(wf_id):
        raise ValueError("工作流 ID 不合法")
    path = WORKFLOWS_DIR / f"{wf_id}.json"
    if not path.is_file():
        raise ValueError("工作流不存在")

    warnings: List[str] = []
    if raw_json is not None:
        data = json.loads(raw_json) if isinstance(raw_json, str) else raw_json
        errors, warnings = validate_comfy_graph(data)
        if errors:
            raise ValueError("；".join(errors))
        path.resolve().relative_to(WORKFLOWS_DIR.resolve())
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    sidecar = _load_meta(wf_id)
    if bindings is not None:
        sidecar["bindings"] = _normalize_bindings(bindings)
    if name is not None and name.strip():
        sidecar["name"] = name.strip()[:80]
    if summary is not None:
        sidecar["summary"] = summary.strip()[:300]
    _save_meta(wf_id, sidecar)

    detail = get_workflow_detail(wf_id)
    assert detail is not None
    detail["warnings"] = warnings
    return detail


def duplicate_workflow(source_id: str, new_id: str, name: Optional[str] = None) -> Dict[str, Any]:
    if new_id in META:
        raise ValueError("目标 ID 与系统内置节点图冲突，请换一个名称")
    if not SAFE_WF_ID_RE.match(new_id):
        raise ValueError("新工作流 ID 只能包含字母、数字、下划线、短横线（2-64位）")
    src = get_workflow_detail(source_id)
    if not src:
        raise ValueError("源工作流不存在")
    dest = WORKFLOWS_DIR / f"{new_id}.json"
    if dest.exists():
        raise ValueError(f"工作流 ID「{new_id}」已存在")
    dest.write_text(json.dumps(src["raw_json"], ensure_ascii=False, indent=2), encoding="utf-8")
    _save_meta(
        new_id,
        {
            "name": (name or f"{src['name']}（副本）").strip()[:80],
            "category": "自定义可编辑",
            "summary": src["summary"],
            "bindings": src.get("effective_bindings") or [],
        },
    )
    detail = get_workflow_detail(new_id)
    assert detail is not None
    return detail


def delete_workflow(wf_id: str) -> bool:
    if wf_id in META:
        return False
    if not SAFE_WF_ID_RE.match(wf_id):
        return False
    path = WORKFLOWS_DIR / f"{wf_id}.json"
    if not path.is_file():
        return False
    path.unlink()
    mp = _meta_path(wf_id)
    if mp.is_file():
        mp.unlink(missing_ok=True)
    return True
