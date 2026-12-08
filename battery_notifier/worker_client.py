# battery_notifier/worker_client.py
"""Cloudflare Worker relay client facade for BIDAR Guard (battery_notifier).

Delegates all HTTP transport, session pooling, route fallback, retries, and
endpoint serialization to :class:`bidar_core.RelayClient`, while preserving
existing constructor arguments, attributes, and ``requests`` patch points.
"""
from __future__ import annotations

from typing import Optional

import requests

from bidar_core.client import RelayClient

from .connection import get_effective_proxy

_REAL_REQUESTS = requests


def _patched_requests_override():
    """Return the patched module if a test replaced ``worker_client.requests``."""
    return requests if requests is not _REAL_REQUESTS else None


class WorkerClient(RelayClient):
    """Backward-compatible relay client for battery-music-notifier / BIDAR Guard."""

    def __init__(self, worker_url: str, token: str = "", config=None, **kwargs):
        self._direct_proxies = {"http": None, "https": None}
        kwargs.setdefault("proxy_resolver", get_effective_proxy)
        kwargs.setdefault("requester_factory", _patched_requests_override)
        super().__init__(worker_url, token=token, config=config, **kwargs)

    @property
    def _proxies(self) -> Optional[dict]:
        return self._transport.primary_proxies

    @_proxies.setter
    def _proxies(self, value: Optional[dict]) -> None:
        if self._transport.routes:
            self._transport.routes[0].proxies = value

    @property
    def _alt_proxies(self) -> Optional[dict]:
        return self._transport.fallback_proxies

    @_alt_proxies.setter
    def _alt_proxies(self, value: Optional[dict]) -> None:
        if len(self._transport.routes) > 1:
            self._transport.routes[1].proxies = value

    def _request_with_fallback(self, method: str, path: str, payload: Optional[dict]) -> dict:
        return self._request_json(method, path, payload=payload)
