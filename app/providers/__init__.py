from __future__ import annotations

from typing import Dict, List

from .base import ProviderError, ProviderRequest, ProviderResult, RetouchProvider
from .custom_api import CustomChannelProvider, find_custom_channel, parse_custom_channels
from .flux_fal import FluxFalProvider
from .gemini import GeminiImageProvider
from .mock import MockProvider
from .openai_gpt import OpenAIGptImageProvider
from .qwen_wan import QwenWanProvider
from .runninghub import RunningHubProvider
from .seedream import SeedreamArkProvider

PROVIDERS: Dict[str, RetouchProvider] = {
    "mock": MockProvider(),
    "openai_gpt": OpenAIGptImageProvider(),
    "gemini": GeminiImageProvider(),
    "flux_fal": FluxFalProvider(),
    "seedream": SeedreamArkProvider(),
    "qwen_wan": QwenWanProvider(),
    "runninghub": RunningHubProvider(),
    "custom_api": CustomChannelProvider(),
}


def get_provider(name: str) -> RetouchProvider:
    if name in PROVIDERS:
        return PROVIDERS[name]
    if name.startswith("custom:") and len(name) > 7:
        return CustomChannelProvider(name.split(":", 1)[1])
    raise ProviderError(f"未知的调度引擎: {name}")


def is_valid_provider_id(name: str) -> bool:
    if name in PROVIDERS:
        return True
    if name.startswith("custom:") and len(name) > 7:
        cid = name.split(":", 1)[1]
        return all(c.isalnum() or c in "_-" for c in cid)
    return False


def provider_label(name: str, settings: Dict[str, str] | None = None) -> str:
    from ..config import PROVIDER_LABELS

    if name in PROVIDER_LABELS:
        return PROVIDER_LABELS[name]
    if name.startswith("custom:") and settings is not None:
        ch = find_custom_channel(settings, name.split(":", 1)[1])
        if ch:
            return f"自定义 · {ch['name']}"
    return name


def provider_status_list(settings: Dict[str, str], include_custom_channels: bool = False) -> List[Dict[str, object]]:
    from ..config import PROVIDER_LABELS

    items: List[Dict[str, object]] = []
    for key, provider in PROVIDERS.items():
        if key == "custom_api" and include_custom_channels:
            # Skip generic alias if we list concrete custom channels separately
            continue
        items.append(
            {
                "id": key,
                "label": PROVIDER_LABELS.get(key, key),
                "configured": provider.is_configured(settings),
                "is_custom": key == "custom_api",
            }
        )
    if include_custom_channels:
        for ch in parse_custom_channels(settings):
            if not ch["enabled"]:
                continue
            ok = bool(ch["api_key"] and ch["base_url"] and ch["model"])
            items.append(
                {
                    "id": f"custom:{ch['id']}",
                    "label": f"自定义 · {ch['name']}",
                    "configured": ok,
                    "is_custom": True,
                    "protocol": ch["protocol"],
                    "model": ch["model"],
                }
            )
    return items


__all__ = [
    "PROVIDERS",
    "ProviderError",
    "ProviderRequest",
    "ProviderResult",
    "RetouchProvider",
    "get_provider",
    "is_valid_provider_id",
    "provider_label",
    "provider_status_list",
]
