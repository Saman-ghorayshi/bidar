"""bidar_core -- Shared cross-device relay, proxy-fallback, and framing SDK for BIDAR."""
from __future__ import annotations

BRAND_NAME = "BIDAR"
PACKAGE_NAME = "bidar-core"
__version__ = "2.6.0"

from .client import RelayClient
from .errors import (
    RelayAuthError,
    RelayError,
    RelayForbiddenError,
    RelayNetworkError,
    RelayNotFoundError,
    RelayRateLimitError,
    RelayServerError,
    error_from_response,
    raise_for_relay_error,
)
from .framing import (
    FRAME_HEADER,
    MAX_FRAME_BYTES,
    PROTO_VERSION,
    encode_frame,
    recv_exact,
    recv_frame,
    send_frame,
)
from .net import (
    COMMON_PROXY_PORTS,
    DEFAULT_FALLBACK_SOCKS_PROXY,
    DIRECT_KEYWORDS,
    bounded_run,
    format_proxies_dict,
    is_direct_proxy,
    proxy_from_env,
    resolve_home_dir,
    resolve_proxy,
    sanitize_proxy_url,
)
from .transport import RawResponse, RelayRoute, RelayTransport, TransportStats, build_routes

__all__ = [
    "BRAND_NAME",
    "COMMON_PROXY_PORTS",
    "DEFAULT_FALLBACK_SOCKS_PROXY",
    "DIRECT_KEYWORDS",
    "FRAME_HEADER",
    "MAX_FRAME_BYTES",
    "PACKAGE_NAME",
    "PROTO_VERSION",
    "RawResponse",
    "RelayAuthError",
    "RelayClient",
    "RelayError",
    "RelayForbiddenError",
    "RelayNetworkError",
    "RelayNotFoundError",
    "RelayRateLimitError",
    "RelayRoute",
    "RelayServerError",
    "RelayTransport",
    "TransportStats",
    "__version__",
    "bounded_run",
    "build_routes",
    "encode_frame",
    "error_from_response",
    "format_proxies_dict",
    "is_direct_proxy",
    "proxy_from_env",
    "raise_for_relay_error",
    "recv_exact",
    "recv_frame",
    "resolve_home_dir",
    "resolve_proxy",
    "sanitize_proxy_url",
    "send_frame",
]
