# Proxy, VPN & Censorship Resilience

The relay path is plain HTTPS to Cloudflare, so it works through any proxy or VPN with zero config.

---

## Censorship Recipes

- **Auto-detects local proxies** on common ports and verifies each with a protocol-specific handshake (SOCKS5 handshake or HTTP CONNECT):

| Port | Protocol | Client |
|---|---|---|
| `12334` | SOCKS5 | Hiddify (Mixed) |
| `10808` | SOCKS5 | v2rayN (SOCKS5) |
| `10809` | HTTP | v2rayN (HTTP) |
| `7890` | HTTP | Clash / Mihomo |
| `2080` | SOCKS5 | Nekoray / Sing-box |
| `1080` | SOCKS5 | Shadowsocks |
| `1081` | SOCKS5 | Alt V2Ray |

- **Priority order:** explicit config `proxy_url` > `HTTPS_PROXY`/`HTTP_PROXY`/`ALL_PROXY` env vars > auto-detected local proxy > direct.
- **Escape hatch:** set `proxy_url = "direct"` in `config.toml` (or pick *Direct* in the GUI) to forbid proxying and port scanning completely.
- **Route fallback:** `WorkerClient` tries the primary route and retries once on the alternate route (`direct <-> socks5h://127.0.0.1:10808`) on connection failure.

Maintaining/deploying from inside a censored network:

| Task | Recipe |
|---|---|
| `npx wrangler ...` | undici ignores SOCKS; use the HTTP listener: `set HTTPS_PROXY=http://127.0.0.1:10809` |
| `pip install` behind SOCKS | `pip install --proxy http://127.0.0.1:10809 ...` |
| `workers.dev` DNS-blocked | attach a custom domain in Cloudflare (`battery-music domain example.com`) |

---

## VPN Detection

`connection.py` detects active VPNs by checking virtual network interfaces:
- **Android/Termux:** scans `/sys/class/net` for `tun*`, `tap*`, `ppp*`
- **Windows:** PowerShell checks for Wintun, TAP, WireGuard, OpenVPN adapters (guarded by a WMI/PowerShell circuit breaker + subprocess timeout)
- **Linux/macOS:** `ip link` / `ifconfig` for tunnel interfaces

When VPN is active:
- UDP beacon and subnet scan are skipped (VPN blocks LAN broadcast)
- USB ADB tunnel (`127.0.0.1`), cached IP, Worker relay, and Telegram fallback continue working

---

## Smart Server Discovery & ACK Protocol (Local Socket Mode)

In `serve`/`client` mode (Tier 2), the client tries 4 methods, fastest first:
1. **USB ADB tunnel** (`127.0.0.1`) — PING verified, works under VPN
2. **UDP beacon broadcast** — server broadcasts `BATTERY_MUSIC_BEACON_V1` on UDP port `8002`
3. **Cached IP** — `~/.config/bidar/last_server.json` (or legacy `~/.config/battery-music-notifier/last_server.json`)
4. **Subnet scan** — concurrently probes all 254 IPs in `/24`, each open port PING-verified

Every command is acknowledged:
```text
Client -> Server:  "START" (or "<secret>:START")
Server -> Client:  "ACK:START"
```
- 5 s ACK timeout; after 3 consecutive ACK failures, client switches to cloud fallback
- Server answers `PING` with `PONG` and accepts `START`, `STOP`, `THIEF_ALERT`, `THIEF_STOP`
- Client connections use a 2 s socket timeout
