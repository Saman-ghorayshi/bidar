"""Connection-pooled, proxy-fallback HTTP transport for BIDAR relay clients."""
from __future__ import annotations

import logging
import random
import time
from dataclasses import dataclass
from typing import Any, Callable, Optional

import requests
from requests.adapters import HTTPAdapter
from requests.exceptions import ConnectionError as ReqConnError, Timeout

from .net import DEFAULT_FALLBACK_SOCKS_PROXY, format_proxies_dict, is_direct_proxy

log = logging.getLogger(__name__)

_TRANSIENT_EXC = (Timeout, ReqConnError)
_TRANSIENT_STATUSES = frozenset({502, 503, 504})


@dataclass
class RelayRoute:
    """Single candidate transport route (direct or proxied)."""

    name: str
    proxies: Optional[dict[str, Optional[str]]]


@dataclass
class TransportStats:
    """Lightweight observability counters for diagnostics & GUI status bars."""

    requests_total: int = 0
    retries_total: int = 0
    route_switches: int = 0
    last_status: int = 0
    last_error: str = ""
    last_latency_ms: float = 0.0
    active_route: str = ""


@dataclass
class RawResponse:
    """Normalized result returned by ``RelayTransport.request``."""

    ok: bool
    status_code: int
    data: Optional[dict]
    content: bytes = b""
    error: str = ""
    route: str = ""


def build_routes(
    effective_proxy: Optional[str],
    *,
    direct_requested: bool = False,
    fallback_socks_proxy: Optional[str] = DEFAULT_FALLBACK_SOCKS_PROXY,
) -> list[RelayRoute]:
    """Build ordered failover routes respecting explicit direct opt-out."""
    if direct_requested:
        return [RelayRoute("direct", format_proxies_dict(None))]
    if effective_proxy:
        return [
            RelayRoute("proxy", format_proxies_dict(effective_proxy)),
            RelayRoute("direct", format_proxies_dict(None)),
        ]
    routes = [RelayRoute("auto_direct", None)]
    if fallback_socks_proxy:
        routes.append(
            RelayRoute("fallback_socks", format_proxies_dict(fallback_socks_proxy))
        )
    return routes


def _route_needs_socks(proxies: Optional[dict[str, Optional[str]]]) -> bool:
    if not isinstance(proxies, dict):
        return False
    return any(isinstance(v, str) and v.startswith("socks") for v in proxies.values())


def _safe_status_code(resp: Any) -> int:
    code = getattr(resp, "status_code", 200)
    return code if isinstance(code, int) else 200


def _try_json(resp: Any) -> Optional[dict]:
    try:
        parsed = resp.json()
    except Exception:
        return None
    return parsed if isinstance(parsed, dict) else None


class RelayTransport:
    """HTTP transport combining ``requests.Session`` pooling, route sticking,
    per-route SOCKS checks, and bounded retries for idempotent calls.
    """

    def __init__(
        self,
        base_url: str,
        *,
        effective_proxy: Optional[str] = None,
        direct_requested: bool = False,
        fallback_socks_proxy: Optional[str] = DEFAULT_FALLBACK_SOCKS_PROXY,
        timeout: float = 10.0,
        max_retries: int = 1,
        retry_backoff: float = 0.2,
        requester_factory: Optional[Callable[[], Any]] = None,
    ) -> None:
        self.base_url = (base_url or "").rstrip("/")
        self.effective_proxy = effective_proxy
        self.direct_requested = direct_requested
        self.timeout = float(timeout)
        self.max_retries = max(0, int(max_retries))
        self.retry_backoff = max(0.0, float(retry_backoff))
        self._requester_factory = requester_factory
        self._session: Optional[requests.Session] = None
        self.stats = TransportStats()

        self.routes = build_routes(
            effective_proxy,
            direct_requested=direct_requested,
            fallback_socks_proxy=fallback_socks_proxy,
        )
        self.stats.active_route = self.routes[0].name if self.routes else ""

    @property
    def primary_proxies(self) -> Optional[dict[str, Optional[str]]]:
        return self.routes[0].proxies if self.routes else None

    @property
    def fallback_proxies(self) -> Optional[dict[str, Optional[str]]]:
        return self.routes[1].proxies if len(self.routes) > 1 else None

    def _get_session(self) -> requests.Session:
        if self._session is None:
            sess = requests.Session()
            # Routes manage proxies explicitly; never let ambient env vars hijack "direct".
            sess.trust_env = False
            adapter = HTTPAdapter(pool_connections=4, pool_maxsize=8)
            sess.mount("https://", adapter)
            sess.mount("http://", adapter)
            self._session = sess
        return self._session

    def _get_sender(self) -> Any:
        if self._requester_factory is not None:
            override = self._requester_factory()
            if override is not None:
                return override
        return self._get_session()

    def close(self) -> None:
        """Close the underlying pooled ``requests.Session`` if initialized."""
        if self._session is not None:
            try:
                self._session.close()
            except Exception:
                pass
            self._session = None

    def _dispatch(
        self,
        sender: Any,
        method: str,
        url: str,
        *,
        headers: Optional[dict],
        payload: Optional[dict],
        proxies: Optional[dict[str, Optional[str]]],
    ) -> Any:
        upper = method.upper()
        kwargs: dict[str, Any] = {
            "headers": headers,
            "proxies": proxies,
            "timeout": self.timeout,
        }
        if upper == "GET":
            return sender.get(url, **kwargs)
        if upper == "POST":
            return sender.post(url, json=payload if payload is not None else {}, **kwargs)
        kwargs["json"] = payload
        return sender.request(upper, url, **kwargs)

    def _parse_response(self, resp: Any, *, raw_bytes: bool, route_name: str) -> RawResponse:
        status = _safe_status_code(resp)
        if raw_bytes:
            if status == 200:
                content = getattr(resp, "content", b"")
                return RawResponse(
                    ok=True,
                    status_code=200,
                    data=None,
                    content=content if isinstance(content, (bytes, bytearray)) else b"",
                    route=route_name,
                )
            parsed = _try_json(resp)
            err = (parsed or {}).get("error") or f"http_{status}"
            return RawResponse(ok=False, status_code=status, data=parsed, error=err, route=route_name)

        data = _try_json(resp)
        if status >= 400:
            err = (data or {}).get("error") or f"http_{status}"
            body = data if isinstance(data, dict) else {}
            return RawResponse(
                ok=False,
                status_code=status,
                data={**body, "ok": False, "error": err},
                error=err,
                route=route_name,
            )

        if data is None:
            return RawResponse(
                ok=False,
                status_code=status,
                data={"ok": False, "error": f"invalid_json_status_{status}"},
                error=f"invalid_json_status_{status}",
                route=route_name,
            )
        err = str(data.get("error", "")) if not data.get("ok") else ""
        return RawResponse(
            ok=bool(data.get("ok")),
            status_code=status,
            data=data,
            error=err,
            route=route_name,
        )

    def _promote_route(self, index: int) -> None:
        if index <= 0 or index >= len(self.routes):
            return
        working = self.routes.pop(index)
        self.routes.insert(0, working)
        self.stats.route_switches += 1
        self.stats.active_route = working.name
        log.info("Relay route switched to %s (%s)", working.name, working.proxies)

    def request(
        self,
        method: str,
        path: str,
        *,
        headers: Optional[dict] = None,
        payload: Optional[dict] = None,
        raw_bytes: bool = False,
        idempotent: Optional[bool] = None,
    ) -> RawResponse:
        """Execute an HTTP call across candidate routes with bounded transient retries."""
        if not self.base_url:
            err = "connection_failed: empty base_url"
            self.stats.last_error = err
            return RawResponse(ok=False, status_code=0, data={"ok": False, "error": err}, error=err)

        is_idempotent = (method.upper() == "GET") if idempotent is None else bool(idempotent)
        attempts = 1 + (self.max_retries if is_idempotent else 0)
        url = f"{self.base_url}{path}"

        last_error = "connection_failed"
        last_status = 0

        for attempt in range(attempts):
            saw_transient = False

            for idx, route in enumerate(list(self.routes)):
                if _route_needs_socks(route.proxies):
                    try:
                        import socks  # noqa: F401
                    except ImportError:
                        if last_error == "connection_failed":
                            last_error = "socks_unavailable: PySocks not installed"
                        log.debug("%s route skipped: PySocks not installed", route.name)
                        continue

                self.stats.requests_total += 1
                t0 = time.monotonic()
                try:
                    sender = self._get_sender()
                    resp = self._dispatch(
                        sender,
                        method,
                        url,
                        headers=headers,
                        payload=payload,
                        proxies=route.proxies,
                    )
                    latency_ms = (time.monotonic() - t0) * 1000.0
                    status = _safe_status_code(resp)
                    last_status = status

                    if status in _TRANSIENT_STATUSES:
                        saw_transient = True
                        last_error = f"http_{status}"
                        log.debug("%s %s -> transient HTTP %d via %s", method, path, status, route.name)
                        continue

                    parsed = self._parse_response(resp, raw_bytes=raw_bytes, route_name=route.name)
                    self.stats.last_status = status
                    self.stats.last_latency_ms = latency_ms
                    self.stats.last_error = parsed.error
                    self.stats.active_route = route.name
                    self._promote_route(idx)
                    return parsed

                except _TRANSIENT_EXC as e:
                    saw_transient = True
                    last_error = f"connection_failed: {e}"
                    log.debug("%s %s via %s transient failure: %s", method, path, route.name, e)
                except Exception as e:
                    last_error = f"connection_failed: {e}"
                    log.debug("%s %s via %s failed: %s", method, path, route.name, e)

            if not saw_transient or attempt + 1 >= attempts:
                break

            self.stats.retries_total += 1
            if self.retry_backoff > 0:
                delay = min(2.0, self.retry_backoff * (2 ** attempt) + random.uniform(0.0, 0.05))
                time.sleep(delay)

        self.stats.last_status = last_status
        self.stats.last_error = last_error
        return RawResponse(
            ok=False,
            status_code=last_status,
            data={"ok": False, "error": last_error},
            error=last_error,
        )


def route_summary(proxy_url: Optional[str]) -> str:
    """Human-readable label for a proxy URL or direct route."""
    if not proxy_url or is_direct_proxy(proxy_url):
        return "direct"
    return proxy_url
