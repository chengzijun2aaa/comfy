from __future__ import annotations

import asyncio
import httpx
import base64
import mimetypes
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict, List, Optional

from ..models import TemplateSpec

ProgressCallback = Callable[[int, str], Awaitable[None]]


async def fetch_result(client, url, **kwargs):
    """Retry reads of existing tasks only. Never resubmit a generation."""
    for attempt in range(3):
        delay = 0.5 * (2 ** attempt)
        try:
            response = await client.get(url, **kwargs)
        except (httpx.TimeoutException, httpx.NetworkError, httpx.RemoteProtocolError):
            if attempt == 2:
                raise
        else:
            if attempt == 2 or response.status_code not in (408, 429, 500, 502, 503, 504):
                return response
            wait = response.headers.get("Retry-After")
            if wait:
                if not wait.isdecimal() or len(wait) > 3 or int(wait) > 10:
                    return response
                delay = max(delay, int(wait))
        await asyncio.sleep(delay)


class ProviderError(RuntimeError):
    """Raised when an upstream image provider fails cleanly."""


@dataclass
class ProviderRequest:
    input_path: Path
    prompt: str
    template: TemplateSpec
    quality: str
    aspect_ratio: str
    seed: int
    settings: Dict[str, str]
    extra_image_paths: List[Path] = field(default_factory=list)
    on_progress: Optional[ProgressCallback] = None
    text_only: bool = False
    mask_path: Optional[Path] = None
    graph_images: Dict[str, Path] = field(default_factory=dict)


@dataclass
class ProviderResult:
    image_bytes: bytes
    ext: str = ".png"
    model: str = ""
    remote_task_id: str = ""
    cost_usd: float = 0.0
    metadata: Dict[str, Any] = field(default_factory=dict)


def guess_mime(path: Path) -> str:
    mime, _ = mimetypes.guess_type(path.name)
    return mime or "image/png"


def image_to_data_url(path: Path) -> str:
    mime = guess_mime(path)
    b64 = base64.b64encode(path.read_bytes()).decode("ascii")
    return f"data:{mime};base64,{b64}"


def aspect_ratio_to_openai_size(ratio: str) -> str:
    mapping = {
        "1:1": "1024x1024",
        "4:5": "1024x1536",
        "3:4": "1024x1536",
        "2:3": "1024x1536",
        "9:16": "1024x1536",
        "4:3": "1536x1024",
        "3:2": "1536x1024",
        "16:9": "1536x1024",
    }
    return mapping.get(ratio, "1024x1024")


def aspect_ratio_to_seedream_size(ratio: str, quality: str) -> str:
    if quality == "high":
        mapping = {
            "1:1": "2048x2048",
            "3:4": "1728x2304",
            "4:5": "1792x2240",
            "2:3": "1664x2496",
            "9:16": "1440x2560",
            "4:3": "2304x1728",
            "3:2": "2496x1664",
            "16:9": "2560x1440",
        }
    else:
        mapping = {
            "1:1": "1536x1536",
            "3:4": "1248x1664",
            "4:5": "1280x1600",
            "2:3": "1200x1800",
            "9:16": "1088x1920",
            "4:3": "1664x1248",
            "3:2": "1800x1200",
            "16:9": "1920x1088",
        }
    return mapping.get(ratio, "1536x1536")


def detect_image_ext(data: bytes, fallback: str = ".png") -> str:
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return ".png"
    if data[:3] == b"\xff\xd8\xff":
        return ".jpg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp"
    return fallback


class RetouchProvider(ABC):
    name: str

    @abstractmethod
    def is_configured(self, settings: Dict[str, str], template: Optional[TemplateSpec] = None) -> bool:
        ...

    @abstractmethod
    async def run(self, req: ProviderRequest) -> ProviderResult:
        ...
