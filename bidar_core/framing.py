"""Length-prefixed JSON wire framing shared by BIDAR LAN/gateway channels."""
from __future__ import annotations

import json
import socket
import struct
from typing import Optional

PROTO_VERSION = 1
FRAME_HEADER = 4  # big-endian u32 length prefix
MAX_FRAME_BYTES = 1 << 20  # 1 MiB guard against corrupt length prefixes


def encode_frame(obj: dict) -> bytes:
    """Serialize ``obj`` as a 4-byte length-prefixed UTF-8 JSON frame."""
    data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
    if len(data) > MAX_FRAME_BYTES:
        raise ValueError(f"frame too large: {len(data)}")
    return struct.pack(">I", len(data)) + data


def send_frame(sock: socket.socket, obj: dict) -> None:
    """Write a framed JSON object to ``sock``."""
    sock.sendall(encode_frame(obj))


def recv_exact(sock: socket.socket, n: int) -> Optional[bytes]:
    """Read exactly ``n`` bytes from ``sock``, returning None on clean EOF."""
    if n < 0:
        raise ValueError(f"negative byte count: {n}")
    buf = bytearray()
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            return None
        buf.extend(chunk)
    return bytes(buf)


def recv_frame(sock: socket.socket, max_bytes: int = MAX_FRAME_BYTES) -> Optional[dict]:
    """Read one length-prefixed JSON frame from ``sock``, or None on EOF."""
    hdr = recv_exact(sock, FRAME_HEADER)
    if hdr is None:
        return None
    (length,) = struct.unpack(">I", hdr)
    if length > max_bytes:
        raise ValueError(f"frame too large: {length}")
    raw = recv_exact(sock, length)
    if raw is None:
        return None
    return json.loads(raw.decode("utf-8"))
