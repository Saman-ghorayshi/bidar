"""Product-agnostic network, proxy, subprocess, and home-directory helpers."""
from __future__ import annotations

import logging
import os
import subprocess
from pathlib import Path
from typing import Any, Callable, Mapping, Optional, Sequence

log = logging.getLogger(__name__)

DEFAULT_FALLBACK_SOCKS_PROXY = "socks5h://127.0.0.1:10808"

DIRECT_KEYWORDS = frozenset({"direct", "off", "none"})

# Common local proxy ports used by v2rayN, Hiddify, Clash, Nekoray, etc.
COMMON_PROXY_PORTS: dict[int, str] = {
    12334: "socks5://127.0.0.1:12334",
    10808: "socks5://127.0.0.1:10808",
    10809: "http://127.0.0.1:10809",
    7890: "http://127.0.0.1:7890",
    2080: "socks5://127.0.0.1:2080",
    1080: "socks5://127.0.0.1:1080",
    1081: "socks5://127.0.0.1:1081",
}

_PROXY_ENV_KEYS = (
    "HTTPS_PROXY",
    "https_proxy",
    "HTTP_PROXY",
    "http_proxy",
    "ALL_PROXY",
    "all_proxy",
)


def resolve_home_dir(
    app_slug: str = "bidar",
    *,
    legacy_slug: Optional[str] = "battery-music-notifier",
    env_vars: Sequence[str] = ("BIDAR_HOME", "BATTERY_NOTIFIER_HOME"),
    environ: Optional[Mapping[str, str]] = None,
    home_fn: Optional[Callable[[], Path]] = None,
) -> Path:
    """Resolve the application state/config directory with legacy fallback.

    Precedence:
      1. First non-empty path in ``env_vars``
      2. ``~/.config/<app_slug>`` if it already exists
      3. ``~/.config/<legacy_slug>`` if it already exists (upgrades keep tokens)
      4. ``~/.config/<app_slug>`` for fresh installs
    """
    env_map = environ if environ is not None else os.environ
    for var in env_vars:
        val = (env_map.get(var) or "").strip()
        if val:
            return Path(val)

    home = home_fn() if home_fn is not None else Path.home()
    primary = home / ".config" / app_slug
    if primary.exists() or not legacy_slug:
        return primary

    legacy = home / ".config" / legacy_slug
    if legacy.exists():
        return legacy
    return primary


def is_direct_proxy(url: Optional[str]) -> bool:
    """Return True if ``url`` explicitly opts out of proxies."""
    return (url or "").strip().lower() in DIRECT_KEYWORDS


def sanitize_proxy_url(url: str) -> str:
    """Normalize common user-entered proxy strings into a standard URL."""
    url = url.strip()
    if not url:
        return ""

    if is_direct_proxy(url):
        return "direct"

    # Case A: bare port number ("10808", "10809")
    if url.isdigit():
        port = int(url)
        proto = "http" if port in (10809, 7890) else "socks5"
        return f"{proto}://127.0.0.1:{port}"

    # Case B: space-separated scheme and host/port ("socks 10808")
    if " " in url:
        parts = url.split(None, 1)
        proto = "socks5" if "socks" in parts[0].lower() else "http"
        remainder = parts[1].strip()
        if remainder.isdigit():
            return f"{proto}://127.0.0.1:{remainder}"
        return f"{proto}://{remainder}"

    # Case C: explicit protocol ("socks://..." -> "socks5://...")
    if "://" in url:
        proto, remainder = url.split("://", 1)
        if proto.lower() in ("socks", "socks5"):
            return f"socks5://{remainder}"
        return f"{proto.lower()}://{remainder}"

    # Case D: host:port without scheme
    if ":" in url:
        try:
            port = int(url.split(":")[-1])
            if port in (10809, 7890):
                return f"http://{url}"
        except ValueError:
            pass
        return f"socks5://{url}"

    return url


def proxy_from_env(environ: Optional[Mapping[str, str]] = None) -> Optional[str]:
    """Read standard proxy environment variables, normalized via sanitize_proxy_url."""
    env_map = environ if environ is not None else os.environ
    for name in _PROXY_ENV_KEYS:
        val = env_map.get(name)
        if val and val.strip():
            try:
                return sanitize_proxy_url(val.strip())
            except Exception:
                return val.strip()
    return None


def format_proxies_dict(proxy_url: Optional[str]) -> dict[str, Optional[str]]:
    """Build a ``requests`` proxies mapping, using explicit None values for direct."""
    if not proxy_url or is_direct_proxy(proxy_url):
        return {"http": None, "https": None}
    return {"http": proxy_url, "https": proxy_url}


def resolve_proxy(
    config: Any = None,
    *,
    auto_proxy_fn: Optional[Callable[[], Optional[str]]] = None,
    environ: Optional[Mapping[str, str]] = None,
) -> Optional[str]:
    """Resolve effective proxy: explicit config > env vars > auto_proxy_fn > None.

    When ``config.proxy_url`` is one of ``direct``/``off``/``none``, env vars and
    ``auto_proxy_fn`` are skipped and ``None`` is returned.
    """
    cfg_proxy = getattr(config, "proxy_url", "") if config is not None else ""
    if cfg_proxy:
        if is_direct_proxy(cfg_proxy):
            return None
        return cfg_proxy

    env_proxy = proxy_from_env(environ=environ)
    if env_proxy:
        log.debug("Using proxy from environment variable")
        return env_proxy

    if auto_proxy_fn is not None:
        return auto_proxy_fn()
    return None


def bounded_run(args: Sequence[str], timeout: float = 5.0) -> str:
    """Run a short subprocess with a hard timeout, returning stdout or '' on failure."""
    try:
        proc = subprocess.run(
            list(args),
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        return proc.stdout or ""
    except Exception:
        return ""
