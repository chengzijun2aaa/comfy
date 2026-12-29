from __future__ import annotations

import re
import threading
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import yaml

from .config import TEMPLATES_DIR
from .models import TemplateSpec

SAFE_ID_RE = re.compile(r"^[a-zA-Z0-9_-]{2,64}$")


class TemplateRegistry:
    def __init__(self, directory: Path = TEMPLATES_DIR) -> None:
        self.directory = directory
        self._lock = threading.RLock()
        self._cache: Dict[str, TemplateSpec] = {}
        self._files: Dict[str, Path] = {}
        self.reload()

    def reload(self) -> List[TemplateSpec]:
        with self._lock:
            self.directory.mkdir(parents=True, exist_ok=True)
            cache: Dict[str, TemplateSpec] = {}
            files: Dict[str, Path] = {}
            for path in sorted(self.directory.glob("*.yaml")) + sorted(self.directory.glob("*.yml")):
                raw = path.read_text(encoding="utf-8")
                data = yaml.safe_load(raw)
                if not isinstance(data, dict):
                    continue
                spec = TemplateSpec.model_validate(data)
                cache[spec.id] = spec
                files[spec.id] = path
            self._cache = cache
            self._files = files
            return self.list_all()

    def list_all(self, category: Optional[str] = None) -> List[TemplateSpec]:
        with self._lock:
            items = list(self._cache.values())
        if category and category != "all":
            items = [t for t in items if t.category == category]
        return sorted(items, key=lambda t: (t.sort_order, t.code, t.id))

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
            path = self._files.get(spec.id) or (self.directory / f"{spec.id}.yaml")
            path.resolve().relative_to(self.directory.resolve())
            path.write_text(yaml_content.strip() + "\n", encoding="utf-8")
            self._cache[spec.id] = spec
            self._files[spec.id] = path
        return spec, path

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
    ) -> str:
        parts = [spec.prompt_template.strip()]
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
