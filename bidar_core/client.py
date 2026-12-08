"""Product-agnostic BIDAR Relay client built on top of RelayTransport."""
from __future__ import annotations

import base64
import json
import logging
from typing import Any, Callable, Optional

from .errors import error_from_response
from .net import DEFAULT_FALLBACK_SOCKS_PROXY, is_direct_proxy, resolve_proxy
from .transport import RelayTransport, TransportStats

log = logging.getLogger(__name__)

_MAX_DEVICE_NAME = 100
_MAX_DEVICE_PLATFORM = 50


class RelayClient:
    """Reusable client for the BIDAR relay protocol (Cloudflare Worker / Node).

    Owns transport lifecycle (connection pooling, proxy/direct fallback, bounded
    retries), bearer + device-identity headers, 6-digit pairing, alert/event
    signaling, short-lived binary snapshots, arm/challenge auth, and admin APIs.
    """

    def __init__(
        self,
        base_url: str,
        token: str = "",
        config: Any = None,
        *,
        proxy: Optional[str] = None,
        direct: Optional[bool] = None,
        device_name: str = "",
        device_platform: str = "",
        timeout: float = 10.0,
        max_retries: int = 1,
        retry_backoff: float = 0.2,
        fallback_socks_proxy: Optional[str] = DEFAULT_FALLBACK_SOCKS_PROXY,
        transport: Optional[RelayTransport] = None,
        proxy_resolver: Optional[Callable[[Any], Optional[str]]] = None,
        requester_factory: Optional[Callable[[], Any]] = None,
        strict: bool = False,
    ) -> None:
        self.token = token
        self.config = config
        self.device_name = (device_name or getattr(config, "device_name", "") or "").strip()
        self.device_platform = (device_platform or getattr(config, "device_platform", "") or "").strip()
        self.strict = strict
        self._admin_session = ""
        self.last_error = ""

        raw_cfg_proxy = (getattr(config, "proxy_url", "") or "") if config is not None else ""
        direct_requested = (
            bool(direct)
            if direct is not None
            else (is_direct_proxy(raw_cfg_proxy) or is_direct_proxy(proxy))
        )

        if direct_requested:
            effective_proxy: Optional[str] = None
        elif proxy is not None:
            effective_proxy = proxy
        elif proxy_resolver is not None:
            effective_proxy = proxy_resolver(config)
        else:
            effective_proxy = resolve_proxy(config)

        self._proxy = effective_proxy
        self._direct_requested = direct_requested
        self._transport = transport or RelayTransport(
            base_url,
            effective_proxy=effective_proxy,
            direct_requested=direct_requested,
            fallback_socks_proxy=fallback_socks_proxy,
            timeout=timeout,
            max_retries=max_retries,
            retry_backoff=retry_backoff,
            requester_factory=requester_factory,
        )
        self.base_url = self._transport.base_url

    def __enter__(self) -> RelayClient:
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()

    def close(self) -> None:
        """Close the underlying transport session."""
        self._transport.close()

    @property
    def stats(self) -> TransportStats:
        return self._transport.stats

    @property
    def is_paired_token(self) -> bool:
        return bool(self.token)

    def set_identity(self, device_name: str = "", device_platform: str = "") -> None:
        """Set self-reported ``X-Device-Name`` / ``X-Device-Platform`` heartbeat headers."""
        self.device_name = (device_name or "").strip()
        self.device_platform = (device_platform or "").strip()

    def _headers(self, *, admin: bool = False, include_identity: bool = True) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        tok = self._admin_session if admin else self.token
        if tok:
            headers["Authorization"] = f"Bearer {tok}"
        if include_identity and not admin:
            if self.device_name:
                headers["X-Device-Name"] = self.device_name[:_MAX_DEVICE_NAME]
            if self.device_platform:
                headers["X-Device-Platform"] = self.device_platform[:_MAX_DEVICE_PLATFORM]
        return headers

    def _request_json(
        self,
        method: str,
        path: str,
        payload: Optional[dict] = None,
        *,
        admin: bool = False,
        idempotent: Optional[bool] = None,
        include_identity: bool = True,
    ) -> dict:
        res = self._transport.request(
            method,
            path,
            headers=self._headers(admin=admin, include_identity=include_identity),
            payload=payload,
            raw_bytes=False,
            idempotent=idempotent,
        )
        self.last_error = res.error
        data = res.data if isinstance(res.data, dict) else {"ok": False, "error": res.error or "unknown_error"}
        if self.strict and not data.get("ok"):
            raise error_from_response(data, status=res.status_code)
        return data

    def _post(self, path: str, payload: Optional[dict] = None) -> dict:
        return self._request_json("POST", path, payload=payload if payload is not None else {})

    def _get(self, path: str) -> dict:
        return self._request_json("GET", path)

    def _require_admin(self) -> Optional[dict]:
        if self._admin_session:
            return None
        err = {"ok": False, "error": "not_logged_in"}
        if self.strict:
            raise error_from_response(err, status=401)
        return err

    # ---- Health & device lifecycle -----------------------------------------

    def health(self) -> dict:
        """Check relay liveness via ``GET /health`` (handles HTML or JSON bodies)."""
        res = self._transport.request(
            "GET",
            "/health",
            headers={"Accept": "application/json, text/html"},
            raw_bytes=True,
            idempotent=True,
        )
        self.last_error = res.error
        if not res.ok:
            data = {"ok": False, "status": res.status_code, "error": res.error or f"http_{res.status_code}"}
            if self.strict:
                raise error_from_response(data, status=res.status_code)
            return data

        out: dict[str, Any] = {"ok": True, "status": res.status_code}
        if res.content.lstrip().startswith(b"{"):
            try:
                parsed = json.loads(res.content.decode("utf-8"))
                if isinstance(parsed, dict):
                    out.update(parsed)
                    out["ok"] = bool(parsed.get("ok", True))
            except Exception:
                pass
        return out

    def register_with_details(self, device_name: str = "Laptop", platform: str = "Windows") -> dict:
        """Register a new account/device and adopt returned bearer token."""
        resp = self._post("/api/register", {"device_name": device_name, "platform": platform})
        if resp.get("ok") and resp.get("token"):
            self.token = resp["token"]
            if not self.device_name:
                self.device_name = device_name
            if not self.device_platform:
                self.device_platform = platform
        else:
            log.warning("Registration failed: %s", resp.get("error"))
        return resp

    def register(self, device_name: str = "Laptop", platform: str = "Windows") -> Optional[str]:
        """Register this device and return the one-time bearer token, or None."""
        resp = self.register_with_details(device_name=device_name, platform=platform)
        if resp.get("ok") and resp.get("token"):
            return str(resp["token"])
        return None

    def ping(self) -> bool:
        """Send device heartbeat. Returns True on success."""
        if not self.token:
            return False
        resp = self._post("/api/ping", {})
        return bool(resp.get("ok"))

    def pair_generate(self) -> dict:
        """Mint a 6-digit single-use pairing code (5 minute TTL)."""
        return self._post("/api/pair/generate", {})

    def pair_link(
        self,
        code: str,
        device_name: str = "",
        device_platform: str = "",
        *,
        adopt_token: bool = True,
    ) -> dict:
        """Redeem a 6-digit pairing code and optionally adopt the linked token."""
        payload: dict[str, Any] = {"code": code}
        name = (device_name or self.device_name).strip()
        plat = (device_platform or self.device_platform).strip()
        if name:
            payload["device_name"] = name[:_MAX_DEVICE_NAME]
        if plat:
            payload["device_platform"] = plat[:_MAX_DEVICE_PLATFORM]

        resp = self._post("/api/pair/link", payload)
        if adopt_token and resp.get("ok") and resp.get("token"):
            self.token = resp["token"]
            if name and not self.device_name:
                self.device_name = name
            if plat and not self.device_platform:
                self.device_platform = plat
        return resp

    # ---- Alerts, events, snapshots & poll ----------------------------------

    def send_event(self, event_type: str = "THIEF_ALERT", **fields: Any) -> dict:
        """Product-agnostic alert/event emitter returning full relay response."""
        payload: dict[str, Any] = {"alert_type": event_type}
        for key, value in fields.items():
            if value is not None:
                payload[key] = value
        return self._post("/api/alert", payload)

    def send_alert(
        self,
        alert_type: str = "THIEF_ALERT",
        battery_pct: int = -1,
        is_charging: bool = False,
        snapshot_id: Optional[int] = None,
    ) -> bool:
        """Raise an alert (``THIEF_ALERT`` or ``BATTERY``)."""
        resp = self.send_event(
            alert_type,
            battery_pct=battery_pct,
            is_charging=is_charging,
            snapshot_id=snapshot_id,
        )
        if resp.get("ok"):
            return True
        err = resp.get("error", "")
        if err == "banned":
            log.error("Account is banned by admin.")
        else:
            log.warning("Alert failed: %s", err)
        return False

    def clear_alert(self, gate_pin: Optional[str] = None) -> bool:
        """Acknowledge/silence the current alert (optionally providing gate_pin)."""
        if not self.token:
            return False
        payload = {"gate_pin": gate_pin} if gate_pin else {}
        resp = self._post("/api/clear", payload)
        return bool(resp.get("ok"))

    def poll(self) -> dict:
        """Poll relay state (alert status, armed state, latest snapshot, paired devices)."""
        if not self.token:
            err = {"ok": False, "error": "no_token"}
            if self.strict:
                raise error_from_response(err, status=401)
            return err
        return self._get("/api/poll")

    def upload_snapshot(self, image_bytes: bytes) -> Optional[int]:
        """Upload one snapshot frame to R2 cache. Returns snap_id or None."""
        if not image_bytes:
            return None
        b64 = base64.b64encode(image_bytes).decode("ascii")
        resp = self._post("/api/snapshot", {"image": b64})
        if resp.get("ok"):
            return resp.get("snap_id")
        log.warning("Snapshot upload rejected: %s", resp.get("error"))
        return None

    def get_snapshot(self, snap_id: int) -> Optional[bytes]:
        """Download an image snapshot owned by this paired account."""
        res = self._transport.request(
            "GET",
            f"/api/snapshot/{snap_id}",
            headers=self._headers(),
            raw_bytes=True,
            idempotent=True,
        )
        self.last_error = res.error
        if res.ok:
            return res.content
        if self.strict:
            raise error_from_response({"ok": False, "error": res.error}, status=res.status_code)
        return None

    def delete_snapshot(self, snap_id: int) -> dict:
        """Delete a snapshot owned by this account."""
        return self._post("/api/snapshot/delete", {"snap_id": int(snap_id)})

    # ---- Arming, challenges, PIN & personal Telegram opt-in ----------------

    def set_pass_code(self, pass_code: str, current_pass_code: str = "") -> dict:
        """Configure or rotate the remote disarm pass code."""
        payload: dict[str, Any] = {"pass_code": pass_code}
        if current_pass_code:
            payload["current_pass_code"] = current_pass_code
        return self._post("/api/pass/setup", payload)

    def set_alarm_pin(self, pin: str, pass_code: str = "") -> dict:
        """Sync the SHA-256 hashable alarm gate PIN so origin clear can verify it."""
        payload: dict[str, Any] = {"pin": pin}
        if pass_code:
            payload["pass_code"] = pass_code
        return self._post("/api/pin/setup", payload)

    def arm(self, armed: bool = True, pass_code: str = "", key_sig: str = "") -> dict:
        """Arm or disarm the account remotely."""
        payload: dict[str, Any] = {"armed": bool(armed)}
        if pass_code:
            payload["pass_code"] = pass_code
        if key_sig:
            payload["key_sig"] = key_sig
        return self._post("/api/arm", payload)

    # Alias preserved for battery_notifier callers.
    arm_account = arm

    def disarm(self, pass_code: str = "", key_sig: str = "") -> dict:
        """Disarm the account with a pass code or ECDSA challenge signature."""
        return self.arm(False, pass_code=pass_code, key_sig=key_sig)

    def set_disarm_key(self, public_key_b64: str, pass_code: str = "") -> dict:
        """Register an ECDSA P-256 SPKI public key for biometric/hardware disarm."""
        payload: dict[str, Any] = {"public_key": public_key_b64}
        if pass_code:
            payload["pass_code"] = pass_code
        return self._post("/api/key/setup", payload)

    def arm_challenge(self) -> dict:
        """Fetch a single-use 120s nonce for hardware-key signing."""
        return self._get("/api/arm/challenge")

    def notify_setup(self, bot_token: str, chat_id: str) -> dict:
        """Configure per-account personal Telegram bot alert delivery on THIEF_ALERT."""
        return self._post("/api/notify/setup", {"bot_token": bot_token, "chat_id": chat_id})

    def notify_clear(self) -> dict:
        """Remove personal Telegram bot credentials from the relay."""
        return self._post("/api/notify/clear", {})

    # ---- Admin endpoints ---------------------------------------------------

    def admin_login(self, admin_key: str) -> bool:
        """Authenticate as admin and retain session token."""
        resp = self._request_json(
            "POST",
            "/admin/login",
            {"admin_key": admin_key},
            admin=False,
            include_identity=False,
        )
        if resp.get("ok") and resp.get("session_key"):
            self._admin_session = str(resp["session_key"])
            return True
        return False

    def admin_stats(self) -> dict:
        """Fetch aggregate stats and recent users (admin)."""
        err = self._require_admin()
        if err is not None:
            return err
        return self._request_json("GET", "/admin/stats", admin=True, include_identity=False)

    def admin_ban(self, user_id: int) -> bool:
        """Ban an account by numeric user_id (admin)."""
        if self._require_admin() is not None:
            return False
        resp = self._request_json(
            "POST", "/admin/ban", {"user_id": user_id}, admin=True, include_identity=False
        )
        return bool(resp.get("ok"))

    def admin_unban(self, user_id: int) -> bool:
        """Unban an account by numeric user_id (admin)."""
        if self._require_admin() is not None:
            return False
        resp = self._request_json(
            "POST", "/admin/unban", {"user_id": user_id}, admin=True, include_identity=False
        )
        return bool(resp.get("ok"))

    def admin_broadcast(self, alert_type: str = "TEST") -> dict:
        """Broadcast a test alert across active users (admin)."""
        err = self._require_admin()
        if err is not None:
            return err
        return self._request_json(
            "POST", "/admin/broadcast", {"alert_type": alert_type}, admin=True, include_identity=False
        )

    def admin_clear_all(self) -> bool:
        """Clear all active alerts (admin)."""
        if self._require_admin() is not None:
            return False
        resp = self._request_json("POST", "/admin/clear-all", {}, admin=True, include_identity=False)
        return bool(resp.get("ok"))
