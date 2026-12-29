from __future__ import annotations

import re
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import yaml

from .config import TEMPLATES_DIR
from .models import RunningHubConfig, TemplateSpec

SAFE_ID_RE = re.compile(r"^[a-zA-Z0-9_-]{2,64}$")

CATEGORY_ORDER = [
    "pro_photo",
    "portrait",
    "commercial_portrait",
    "ecommerce",
    "local_biz",
    "cosplay",
    "scene_vfx",
    "comfy",
    "food",
    "interior",
]

FX_INTENSITY_INSTRUCTIONS = {
    "克制真实": (
        "FX intensity: SUBTLE & REALISTIC. Prioritize camera-straight-out authenticity; "
        "keep atmospheric effects gentle, light falloff natural, and zero exaggerated fantasy glow."
    ),
    "标准出片": (
        "FX intensity: BALANCED EDITORIAL. Deliver noticeable Xiaohongshu-ready visual impact, "
        "cohesive mood lighting, and tasteful atmospheric particles while preserving photorealism."
    ),
    "电影强化": (
        "FX intensity: CINEMATIC HERO SHOT. Amplify dramatic volumetric lighting, rim glow, "
        "dynamic particles/petals/sparks/mist, and movie-poster depth while keeping textures realistic."
    ),
}


def default_workflow_ref_for(spec: TemplateSpec) -> str:
    if spec.workflow_ref:
        return spec.workflow_ref
    if spec.id == "rh_02_cos_hair_vfx_pipeline" or spec.category == "cosplay":
        return "wf_02_cosplay_vfx_2stage"
    if spec.id == "rh_03_ecom_logo_lock" or spec.category in ("ecommerce", "local_biz", "food", "interior"):
        return "wf_03_ecom_logo_lock"
    if spec.category == "scene_vfx":
        return "wf_04_scene_atmosphere_vfx"
    return "wf_01_hybrid_portrait_relight"


class TemplateRegistry:
    def __init__(self, directory: Path = TEMPLATES_DIR) -> None:
        self.directory = directory
        self._lock = threading.RLock()
        self._cache: Dict[str, TemplateSpec] = {}
        self._files: Dict[str, Path] = {}
        self._signature: Tuple[int, int] = (0, 0)
        self.reload()

    def _compute_signature(self) -> Tuple[int, int]:
        if not self.directory.exists():
            return (0, 0)
        count = 0
        max_mtime = 0
        for p in self.directory.rglob("*.y*ml"):
            if p.suffix.lower() in (".yaml", ".yml"):
                count += 1
                try:
                    mt = p.stat().st_mtime_ns
                    if mt > max_mtime:
                        max_mtime = mt
                except OSError:
                    continue
        return (count, max_mtime)

    def _ensure_fresh(self) -> None:
        sig = self._compute_signature()
        if sig != self._signature:
            self.reload()

    def reload(self) -> List[TemplateSpec]:
        with self._lock:
            self.directory.mkdir(parents=True, exist_ok=True)
            cache: Dict[str, TemplateSpec] = {}
            files: Dict[str, Path] = {}
            yaml_files = sorted(
                list(self.directory.rglob("*.yaml")) + list(self.directory.rglob("*.yml")),
                key=lambda p: str(p),
            )
            max_mtime = 0
            for path in yaml_files:
                try:
                    mt = path.stat().st_mtime_ns
                    if mt > max_mtime:
                        max_mtime = mt
                except OSError:
                    pass
                raw = path.read_text(encoding="utf-8")
                data = yaml.safe_load(raw)
                if not isinstance(data, dict):
                    continue
                spec = TemplateSpec.model_validate(data)
                if not spec.workflow_ref:
                    spec.workflow_ref = default_workflow_ref_for(spec)
                cache[spec.id] = spec
                files[spec.id] = path
            self._cache = cache
            self._files = files
            self._signature = (len(yaml_files), max_mtime)
            return list(self._cache.values())

    def list_all(
        self,
        category: Optional[str] = None,
        subcategory: Optional[str] = None,
        q: Optional[str] = None,
    ) -> List[TemplateSpec]:
        with self._lock:
            self._ensure_fresh()
            items = list(self._cache.values())
        if category and category != "all":
            items = [t for t in items if t.category == category]
        if subcategory and subcategory != "all":
            items = [t for t in items if t.subcategory == subcategory]
        if q and q.strip():
            kw = q.strip().lower()
            items = [
                t
                for t in items
                if kw in t.code.lower()
                or kw in t.name.lower()
                or kw in t.description.lower()
                or kw in t.category_label.lower()
                or kw in t.subcategory_label.lower()
                or kw in t.viral_hook.lower()
                or any(kw in tag.lower() for tag in t.tags)
                or any(kw in vfx.lower() for vfx in t.vfx_elements)
            ]
        return sorted(
            items,
            key=lambda t: (
                CATEGORY_ORDER.index(t.category) if t.category in CATEGORY_ORDER else 99,
                t.sort_order,
                t.code,
                t.id,
            ),
        )

    def category_tree(self) -> List[Dict[str, Any]]:
        """Build 大类 → 小类 hierarchy with counts for cascading UI filters."""
        all_items = self.list_all()
        cat_map: Dict[str, Dict[str, Any]] = {}
        for t in all_items:
            if t.category not in cat_map:
                cat_map[t.category] = {
                    "id": t.category,
                    "label": t.category_label,
                    "count": 0,
                    "subcategories": {},
                }
            entry = cat_map[t.category]
            entry["count"] += 1
            sub_map = entry["subcategories"]
            if t.subcategory not in sub_map:
                sub_map[t.subcategory] = {
                    "id": t.subcategory,
                    "label": t.subcategory_label,
                    "count": 0,
                }
            sub_map[t.subcategory]["count"] += 1

        ordered = []
        for cat_id in CATEGORY_ORDER:
            if cat_id in cat_map:
                entry = cat_map.pop(cat_id)
                ordered.append(
                    {
                        "id": entry["id"],
                        "label": entry["label"],
                        "count": entry["count"],
                        "subcategories": list(entry["subcategories"].values()),
                    }
                )
        for entry in cat_map.values():
            ordered.append(
                {
                    "id": entry["id"],
                    "label": entry["label"],
                    "count": entry["count"],
                    "subcategories": list(entry["subcategories"].values()),
                }
            )
        return ordered

    def render_menu_text(self) -> str:
        """Generate ready-to-send Xiaohongshu / WeChat preset menu text."""
        lines = [
            "【小红书爆款精修工坊 · 选片菜单 & 套餐价】",
            "保留本人五官 / 真毛孔 / 原穿搭，零 AI 假面，先发水印图满意再交高清原图：",
            "★ 体验钩子：¥3.9 / 1 张（任选编号试质感）",
            "★ 日常/甜妹爆款包：¥29.9 / 5 张 · ¥49.9 / 9 张（朋友圈九宫格）",
            "★ 实景大片/COS高定包：¥39.9 / 4 张 · ¥79 / 9 张",
            "",
        ]
        for cat in self.category_tree():
            lines.append(f"■ {cat['label']}（{cat['count']} 款）")
            for sub in cat["subcategories"]:
                sub_items = self.list_all(category=cat["id"], subcategory=sub["id"])
                lines.append(f"  ▸ {sub['label']}")
                for t in sub_items:
                    vfx = f" [{'/'.join(t.vfx_elements[:3])}]" if t.vfx_elements else ""
                    lines.append(f"    {t.code} {t.name}{vfx} — ¥{t.suggested_price_cny:g}/张")
            lines.append("")
        lines.append("注：可附 1 张参考图定制场景；包月或电商整店批量可再享 7-8 折。")
        return "\n".join(lines)

    def get(self, template_id: str) -> Optional[TemplateSpec]:
        with self._lock:
            return self._cache.get(template_id)

    def get_raw_yaml(self, template_id: str) -> Optional[str]:
        with self._lock:
            path = self._files.get(template_id)
        if not path or not path.is_file():
            return None
        return path.read_text(encoding="utf-8")

    def save_raw_yaml(self, yaml_content: str, expected_id: Optional[str] = None) -> Tuple[TemplateSpec, Path]:
        data = yaml.safe_load(yaml_content)
        if not isinstance(data, dict):
            raise ValueError("YAML 顶层必须是字典对象")
        spec = TemplateSpec.model_validate(data)
        if not SAFE_ID_RE.match(spec.id):
            raise ValueError("模板 id 只能包含字母、数字、下划线、短横线")
        if expected_id and spec.id != expected_id:
            raise ValueError(f"不能修改模板 id（期望 {expected_id}，实际 {spec.id}）")
        with self._lock:
            existing = self._files.get(spec.id)
            if existing:
                path = existing
            else:
                subdir = self.directory / spec.category
                subdir.mkdir(parents=True, exist_ok=True)
                path = subdir / f"{spec.id}.yaml"
            path.resolve().relative_to(self.directory.resolve())
            path.write_text(yaml_content.strip() + "\n", encoding="utf-8")
            self._cache[spec.id] = spec
            self._files[spec.id] = path
        return spec, path

    def bind_workflow(
        self,
        template_id: str,
        workflow_ref: str,
        runninghub_workflow_id: str,
        bindings: List[Dict[str, Any]],
        set_as_default_provider: bool = False,
    ) -> TemplateSpec:
        raw = self.get_raw_yaml(template_id)
        if raw is None:
            raise ValueError(f"模板不存在: {template_id}")
        data = yaml.safe_load(raw)
        if not isinstance(data, dict):
            raise ValueError("模板 YAML 格式异常")
        if workflow_ref:
            data["workflow_ref"] = workflow_ref
        data["runninghub"] = {
            "workflow_id": runninghub_workflow_id.strip(),
            "bindings": bindings,
        }
        if set_as_default_provider:
            data["default_provider"] = "runninghub"
        new_yaml = yaml.safe_dump(data, allow_unicode=True, sort_keys=False, width=100)
        spec, _ = self.save_raw_yaml(new_yaml, expected_id=template_id)
        return spec

    def delete(self, template_id: str) -> bool:
        with self._lock:
            path = self._files.get(template_id)
            if not path or not path.is_file():
                return False
            path.unlink()
            self._files.pop(template_id, None)
            self._cache.pop(template_id, None)
            return True

    def compose_prompt(
        self,
        spec: TemplateSpec,
        preserve_notes: str = "",
        extra_prompt: str = "",
        fx_intensity: str = "标准出片",
        has_ref_image: bool = False,
    ) -> str:
        parts = [spec.prompt_template.strip()]
        intensity_line = FX_INTENSITY_INSTRUCTIONS.get(fx_intensity) or FX_INTENSITY_INSTRUCTIONS["标准出片"]
        parts.append(intensity_line)
        if has_ref_image:
            parts.append(
                "Reference integration: Use the second attached reference image for environment, lighting mood, "
                "color palette, backdrop texture, or garment/prop inspiration, seamlessly matching the subject's "
                "perspective, shadows, and bounce light into that reference world."
            )
        if extra_prompt.strip():
            parts.append(f"Additional style requirement: {extra_prompt.strip()}")
        preserve = preserve_notes.strip() or spec.preserve_defaults.strip()
        if preserve:
            parts.append(f"Must strictly preserve: {preserve}.")
        if spec.realism_suffix.strip():
            parts.append(spec.realism_suffix.strip())
        if spec.negative_constraints.strip():
            parts.append(f"Constraints: {spec.negative_constraints.strip()}")
        return "\n".join(parts)


templates = TemplateRegistry()
