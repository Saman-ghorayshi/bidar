#!/usr/bin/env python3
"""Unit tests for the shared bidar_core SDK (client, transport, net, errors, framing)."""
from __future__ import annotations

import builtins
import socket
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from requests.exceptions import ConnectionError as ReqConnError, Timeout

from bidar_core import (
    RelayAuthError,
    RelayClient,
    RelayForbiddenError,
    RelayNetworkError,
    RelayNotFoundError,
    RelayRateLimitError,
    RelayServerError,
    RelayTransport,
    encode_frame,
    raise_for_relay_error,
    recv_frame,
    resolve_home_dir,
    send_frame,
)


def _mock_resp(status: int = 200, json_body=None, content: bytes = b""):
    resp = MagicMock()
    resp.status_code = status
    resp.content = content
    if json_body is None:
        resp.json.side_effect = ValueError("not json")
    else:
        resp.json.return_value = json_body
    return resp


# ---------------------------------------------------------------------------
# Home directory resolution & migration
# ---------------------------------------------------------------------------

def test_resolve_home_dir_env_precedence(tmp_path):
    bidar_dir = tmp_path / "custom-bidar"
    legacy_dir = tmp_path / "custom-legacy"

    assert resolve_home_dir(
        environ={"BIDAR_HOME": str(bidar_dir), "BATTERY_NOTIFIER_HOME": str(legacy_dir)}
    ) == bidar_dir
    assert resolve_home_dir(environ={"BATTERY_NOTIFIER_HOME": str(legacy_dir)}) == legacy_dir


def test_resolve_home_dir_migrates_seamlessly(tmp_path):
    legacy = tmp_path / ".config" / "battery-music-notifier"
    primary = tmp_path / ".config" / "bidar"

    # Fresh install -> new brand home
    assert resolve_home_dir(environ={}, home_fn=lambda: tmp_path) == primary

    # Existing legacy config dir -> preserved without losing user config/token
    legacy.mkdir(parents=True)
    assert resolve_home_dir(environ={}, home_fn=lambda: tmp_path) == legacy

    # Explicit new brand dir present -> wins over legacy
    primary.mkdir(parents=True)
    assert resolve_home_dir(environ={}, home_fn=lambda: tmp_path) == primary


# ---------------------------------------------------------------------------
# Transport: pooling, route failover, transient retries, SOCKS guard
# ---------------------------------------------------------------------------

def test_transport_reuses_pooled_session_and_closes(monkeypatch):
    created_sessions = []

    class FakeSession:
        def __init__(self):
            self.trust_env = True
            self.mounted = []
            self.closed = False
            self.calls = 0
            created_sessions.append(self)

        def mount(self, prefix, adapter):
            self.mounted.append((prefix, adapter))

        def get(self, url, **kwargs):
            self.calls += 1
            return _mock_resp(200, {"ok": True, "calls": self.calls})

        def post(self, url, **kwargs):
            self.calls += 1
            return _mock_resp(200, {"ok": True})

        def close(self):
            self.closed = True

    monkeypatch.setattr("bidar_core.transport.requests.Session", FakeSession)

    with RelayClient("https://relay.example.com", token="tok_" * 8, direct=True) as client:
        assert client.poll()["calls"] == 1
        assert client.poll()["calls"] == 2
        assert len(created_sessions) == 1
        sess = created_sessions[0]
        assert sess.trust_env is False
        assert [p for p, _ in sess.mounted] == ["https://", "http://"]
        assert client.stats.requests_total == 2

    assert created_sessions[0].closed is True


def test_transport_retries_idempotent_get_but_not_post(monkeypatch):
    monkeypatch.setattr("bidar_core.transport.time.sleep", lambda _s: None)
    sender = MagicMock()
    sender.get.side_effect = [
        Timeout("slow"),
        _mock_resp(200, {"ok": True, "alert_active": 0}),
    ]
    sender.post.side_effect = [Timeout("post slow")]

    client = RelayClient(
        "https://relay.example.com",
        token="tok_" * 8,
        direct=True,
        max_retries=2,
        retry_backoff=0.1,
        requester_factory=lambda: sender,
    )

    poll_res = client.poll()
    assert poll_res["ok"] is True
    assert sender.get.call_count == 2
    assert client.stats.retries_total == 1

    # Non-idempotent POST must not duplicate requests on timeout when single route fails
    alert_ok = client.send_alert()
    assert alert_ok is False
    assert sender.post.call_count == 1


def test_transport_route_fallback_covers_snapshot_and_admin(monkeypatch):
    sender = MagicMock()
    # Route 0 (proxy) hits 502 -> falls back to direct and promotes direct
    sender.get.side_effect = [
        _mock_resp(502, {"ok": False, "error": "bad_gateway"}),
        _mock_resp(200, content=b"\xff\xd8\xffsnap"),
        _mock_resp(200, {"ok": True, "stats": {"total_users": 9}}),
    ]

    client = RelayClient(
        "https://relay.example.com",
        token="tok_" * 8,
        proxy="http://127.0.0.1:10809",
        max_retries=0,
        requester_factory=lambda: sender,
    )
    client._admin_session = "admin_tok"

    snap = client.get_snapshot(7)
    assert snap == b"\xff\xd8\xffsnap"
    assert client.stats.route_switches == 1
    assert client.stats.active_route == "direct"

    # Admin call now starts directly on promoted direct route
    stats = client.admin_stats()
    assert stats["stats"]["total_users"] == 9
    assert sender.get.call_args_list[-1].kwargs["proxies"] == {"http": None, "https": None}


def test_transport_skips_socks_route_if_pysocks_missing(monkeypatch):
    sender = MagicMock()
    sender.get.return_value = _mock_resp(200, {"ok": True, "alert_active": 0})

    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name == "socks":
            raise ImportError("no socks installed")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)

    client = RelayClient(
        "https://relay.example.com",
        token="tok_" * 8,
        proxy="socks5://127.0.0.1:10808",
        requester_factory=lambda: sender,
    )
    res = client.poll()
    assert res["ok"] is True
    assert sender.get.call_count == 1
    assert sender.get.call_args.kwargs["proxies"] == {"http": None, "https": None}


# ---------------------------------------------------------------------------
# Protocol coverage, identity headers, strict mode & health
# ---------------------------------------------------------------------------

def test_client_identity_headers_and_pairing_pin_notify_methods():
    sender = MagicMock()
    sender.post.side_effect = [
        _mock_resp(200, {"ok": True, "code": "482910", "expires_in": 300}),
        _mock_resp(200, {"ok": True, "token": "linked_tok_" * 3}),
        _mock_resp(200, {"ok": True}),
        _mock_resp(200, {"ok": True}),
        _mock_resp(200, {"ok": True}),
        _mock_resp(200, {"ok": True, "deleted": 12}),
        _mock_resp(200, {"ok": True, "alert_active": 1, "alert_type": "CUSTOM_EVT"}),
    ]

    client = RelayClient(
        "https://relay.example.com",
        token="owner_tok_" * 3,
        direct=True,
        device_name="X" * 130,
        device_platform="L" * 80,
        requester_factory=lambda: sender,
    )

    gen = client.pair_generate()
    assert gen["code"] == "482910"
    headers = sender.post.call_args_list[0].kwargs["headers"]
    assert headers["X-Device-Name"] == "X" * 100
    assert headers["X-Device-Platform"] == "L" * 50

    linked = client.pair_link("482910", device_name="Pixel-8", device_platform="Android")
    assert linked["ok"] is True
    assert client.token == "linked_tok_" * 3

    assert client.set_alarm_pin("9876")["ok"] is True
    assert client.notify_setup("123456789:AAAA", "99999")["ok"] is True
    assert client.notify_clear()["ok"] is True
    assert client.delete_snapshot(12)["deleted"] == 12
    assert client.send_event("CUSTOM_EVT", battery_pct=50)["alert_type"] == "CUSTOM_EVT"


def test_health_supports_html_worker_and_json_node():
    sender = MagicMock()
    sender.get.side_effect = [
        _mock_resp(200, content=b"<html><body><h1>OK</h1></body></html>"),
        _mock_resp(200, content=b'{"ok": true, "db": "postgres"}'),
        _mock_resp(503, json_body={"ok": False, "error": "down"}),
    ]
    client = RelayClient(
        "https://relay.example.com",
        direct=True,
        max_retries=0,
        requester_factory=lambda: sender,
    )

    assert client.health() == {"ok": True, "status": 200}
    node_health = client.health()
    assert node_health["ok"] is True and node_health["db"] == "postgres"
    assert client.health()["ok"] is False


def test_strict_mode_and_error_mapping():
    with pytest.raises(RelayAuthError):
        raise_for_relay_error({"ok": False, "error": "invalid_pass"}, status=401)
    with pytest.raises(RelayForbiddenError):
        raise_for_relay_error({"ok": False, "error": "banned"}, status=403)
    with pytest.raises(RelayNotFoundError):
        raise_for_relay_error({"ok": False, "error": "invalid_or_expired"}, status=404)
    with pytest.raises(RelayRateLimitError):
        raise_for_relay_error({"ok": False, "error": "rate_limited"}, status=429)
    with pytest.raises(RelayServerError):
        raise_for_relay_error({"ok": False, "error": "http_500"}, status=500)
    with pytest.raises(RelayNetworkError):
        raise_for_relay_error({"ok": False, "error": "connection_failed: down"}, status=0)

    sender = MagicMock()
    sender.get.return_value = _mock_resp(403, {"ok": False, "error": "banned"})
    strict_client = RelayClient(
        "https://relay.example.com",
        token="tok_" * 8,
        direct=True,
        strict=True,
        requester_factory=lambda: sender,
    )
    with pytest.raises(RelayForbiddenError) as exc_info:
        strict_client.poll()
    assert exc_info.value.code == "banned"
    assert exc_info.value.status == 403


# ---------------------------------------------------------------------------
# Wire framing (shared with sms_client / LAN gateways)
# ---------------------------------------------------------------------------

def test_wire_framing_roundtrip_unicode_and_limit():
    s1, s2 = socket.socketpair()
    try:
        payload = {"t": "sms.event", "body": "سلام دنیا", "seq": 1}
        send_frame(s1, payload)
        assert recv_frame(s2) == payload
    finally:
        s1.close()
        s2.close()

    with pytest.raises(ValueError):
        encode_frame({"blob": "x" * ((1 << 20) + 10)})
