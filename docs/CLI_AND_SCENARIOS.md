# CLI Commands, Connection Tiers & Scenarios

## All Commands

| Command | Description |
|---|---|
| `battery-music init [--force]` | Setup wizard (sound, thresholds, worker, proxy, notifications) |
| `battery-music start [--role auto\|client\|server] [--mode auto\|local\|telegram]` | Auto-detect role (`Termux=client`, `desktop=server`) |
| `battery-music serve [--mode auto\|local\|telegram]` | Start socket/Telegram server on laptop |
| `battery-music client [--host IP] [--mode auto\|local\|telegram]` | Start battery watcher client |
| `battery-music relay` | Start cloud relay listener on laptop |
| `battery-music pair` | Generate 6-digit pairing code |
| `battery-music link CODE` | Pair this device using a 6-digit code |
| `battery-music arm [--mode local\|relay\|both\|telegram] [--force]` | Arm Thief Catcher (alert on charger unplug) |
| `battery-music disarm` | Disarm account remotely |
| `battery-music pass` | Set or change account disarm pass |
| `battery-music pin` | Set or change local alarm PIN gate |
| `battery-music guard` | Arm Windows Intruder Guard (admin terminal) |
| `battery-music guard-enroll` | Enroll owner face model locally |
| `battery-music guard-autostart [--remove]` | Install/remove Task Scheduler guard autostart |
| `battery-music quiet-arm HH:MM-HH:MM [--auto-disarm]` | Schedule nightly quiet-hours arming |
| `battery-music run` | Standalone local battery monitor (single device) |
| `battery-music doctor` | Run 9-point system & network diagnostics |
| `battery-music battery` | Print current battery percentage and charging state |
| `battery-music domain <host>` | Configure custom relay domain |
| `battery-music admin <stats\|ban\|unban\|broadcast\|clear\|login>` | Manage relay users |

---

## Connection Tiers

| Tier | No VPN | Client VPN | Censored Net + Proxy |
|---|---|---|---|
| **Tier 1: Relay (HTTPS)** — default | ✅ | ✅ | ✅ |
| **Tier 2: USB (ADB tunnel)** | ✅ | ✅ | ✅ |
| **Tier 2: Wi-Fi (UDP/subnet scan)** | ✅ | ❌ blocked by VPN | ❌ |
| **Tier 3: Telegram fallback** | ✅ | ✅ (with proxy) | ✅ (with proxy) |
| **Tier 4: Email (SMTP)** | ✅ | ✅ | ✅ |

- **Tier 1 (Worker Relay):** default zero-config HTTPS path via Cloudflare Worker.
- **Tier 2 (Local Socket):** `serve` / `client` over USB ADB (`--host 127.0.0.1`) or LAN Wi-Fi.
- **Tier 3 (Telegram Cloud Fallback):** phone updates the bot description to `START`/`STOP`, laptop polls `getMyDescription`. Works without a `chat_id`.
- **Tier 4 (Email / SMTP):** optional alert emails (port 465 SSL / 587 TLS, App Password recommended).

---

## Internals

- **Battery alert logic:** alerts when `charging and pct >= max_percentage` or `not charging and pct <= min_percentage`. Android `NOT_CHARGING` (optimized charging) is treated as `charging=True` to avoid false Thief Catcher triggers.
- **Audio player fallback chain:** `sounddevice/soundfile` -> `termux-media-player` -> `mpv` -> `ffplay` -> `play` (SoX).
- **Boot auto-start:** Windows Startup VBS (hidden), Linux `~/.config/autostart/*.desktop`, macOS `LaunchAgent` plist.
- **Termux wake lock:** run `termux-wake-lock` so Android doesn't suspend the watcher when the screen locks.

---

## Defaults & Troubleshooting

| Setting | Default | Notes |
|---|---|---|
| `min_percentage` | `20` | Low battery alert threshold |
| `max_percentage` | `100` | Full charge alert threshold |
| `volume` | `0.8` | 0.0 to 1.0 |
| `poll_interval` | `10.0` | Seconds between checks |
| `annoying` | `false` | Loop music until normalized |
| `quiet_hours` | `[22, 8]` | Do not disturb window |
| `alarm_pin` | `"6969"` | Fullscreen alarm gate PIN |

- **Worker unreachable:** run `battery-music doctor` to inspect proxy/VPN routing.
- **Port 8000 in use:** pass `--port 8001` to `serve` and `client`.
- **Broken config.toml:** run `battery-music init --force` to regenerate cleanly.
