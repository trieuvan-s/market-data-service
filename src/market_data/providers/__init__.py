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

# vnstock (nguồn phụ) — chỉ đăng ký nếu cài được (Python <=3.13)
try:
    from .fa.vnstock_provider import VNStockEODProvider, available as _vns_available
    if _vns_available():
        _REGISTRY[VNStockEODProvider.name] = VNStockEODProvider()
except Exception:  # noqa: BLE001
    pass


def get_providers(order: List[str]) -> List[Provider]:
    return [_REGISTRY[name] for name in order if name in _REGISTRY]
