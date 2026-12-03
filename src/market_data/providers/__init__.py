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

# vnstock (nguồn phụ) — đăng ký nếu gói có mặt, nhưng KHÔNG import vnstock lúc này
# (import vnstock nặng + in banner ~7s -> để lazy tới lúc thật sự fetch, giữ startup nhanh).
import importlib.util as _ilu  # noqa: E402

if _ilu.find_spec("vnstock") is not None:
    from .fa.vnstock_provider import VNStockEODProvider  # nhẹ, không import vnstock
    _REGISTRY[VNStockEODProvider.name] = VNStockEODProvider()


def get_providers(order: List[str]) -> List[Provider]:
    return [_REGISTRY[name] for name in order if name in _REGISTRY]
