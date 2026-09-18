"""Provider registry."""
from __future__ import annotations

from typing import Dict, List

from .base import Provider
from .ssi import SSIProvider
from .vndirect import VNDirectProvider

_REGISTRY: Dict[str, Provider] = {
    VNDirectProvider.name: VNDirectProvider(),
    SSIProvider.name: SSIProvider(),
}


def get_providers(order: List[str]) -> List[Provider]:
    return [_REGISTRY[name] for name in order if name in _REGISTRY]
