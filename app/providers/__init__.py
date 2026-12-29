from __future__ import annotations

from typing import Dict, List

from .base import ProviderError, ProviderRequest, ProviderResult, RetouchProvider
from .flux_fal import FluxFalProvider
from .mock import MockProvider
from .openai_gpt import OpenAIGptImageProvider
from .runninghub import RunningHubProvider
from .seedream import SeedreamArkProvider

PROVIDERS: Dict[str, RetouchProvider] = {
    "mock": MockProvider(),
    "openai_gpt": OpenAIGptImageProvider(),
    "flux_fal": FluxFalProvider(),
    "seedream": SeedreamArkProvider(),
    "runninghub": RunningHubProvider(),
}


def get_provider(name: str) -> RetouchProvider:
    if name not in PROVIDERS:
        raise ProviderError(f"未知的调度引擎: {name}")
    return PROVIDERS[name]


def provider_status_list(settings: Dict[str, str]) -> List[Dict[str, object]]:
    from ..config import PROVIDER_LABELS

    items: List[Dict[str, object]] = []
    for key, provider in PROVIDERS.items():
        items.append(
            {
                "id": key,
                "label": PROVIDER_LABELS.get(key, key),
                "configured": provider.is_configured(settings),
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
    "provider_status_list",
]
