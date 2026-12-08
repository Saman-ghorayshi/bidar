# BIDAR — Rebrand Plan, Shared Core Architecture & Product Roadmap

> *"بیدار" (Bīdār) = **Awake · Vigilant · Watchful***

This document defines the brand identity, phased rename plan, shared core SDK architecture (`bidar-core`), and follow-on product roadmap built on the relay + pairing + hardware-key + censorship-resilient proxy engine originally created in `battery-music-notifier`.

---

## 1. Selected Brand & Repository Name

| Layer | Name | Role |
|---|---|---|
| **Umbrella Brand** | **BIDAR** | Unified product line (already coined in `docs/bidar-connect-sms.md`) |
| **GitHub Repository** | **`bidar`** (`Saman-ghorayshi/bidar`) | Single home for core SDK, relay edge/node backends, desktop guard, Android companion, and gateway |
| **Shared Python Core** | **`bidar-core`** (`bidar_core`) | Product-agnostic relay client, proxy/route fallback transport, framing, pairing, challenge/response & typed errors |
| **Relay Backends** | **BIDAR Relay** (`worker/`, `relay-node/`) | Cloudflare Workers + D1 + R2 serverless edge relay & self-hosted Node.js + PostgreSQL relay |
| **Product 1 (Flagship)** | **BIDAR Guard** (`battery_notifier`) | Anti-theft charger sentinel, intruder photo capture + LBPH liveness gate, fullscreen PIN lockscreen & battery alerts |
| **Product 2 (Next)** | **BIDAR Connect** (`sms_client` + LAN/E2E gateway) | Private phone-to-laptop SMS/call triage mirror with automatic OTP redaction and E2E relay fallback |

### Why **`bidar`** wins
- **Semantic fit:** *Bidar* literally means *awake / vigilant* — connecting laptop keep-awake/anti-theft, instant phone-to-laptop alert wakeup, battery vigilance, and always-reachable relay transport.
- **Scales beyond battery alarms:** Avoids locking SMS gateways, intrusion guards, clipboard sync, or watchdog agents inside a repo named `battery-music-notifier`.
- **Short & clean:** 5 letters, readable globally, natural CLI (`bidar` / `bidar-gui`).
- **Runner-up alternatives (if stricter disambiguation on search engines is desired):** `bidar-suite` or `bidar-relay`. Recommended repo tagline:
  *"BIDAR — Censorship-resilient cross-device relay, hardware-key pairing & laptop/phone security suite."*

---

## 2. Shared Core Improvements (`bidar_core`)

Extracting `bidar_core` separates generic cross-device relay mechanics from `battery_notifier` business logic (audio, battery, webcam):

| Module | Purpose | Key Improvements over legacy `WorkerClient` |
|---|---|---|
| `bidar_core.errors` | Typed exception hierarchy (`RelayError`, `RelayNetworkError`, `RelayAuthError`, `RelayForbiddenError`, `RelayNotFoundError`, `RelayRateLimitError`, `RelayServerError`) | New products can use `strict=True` / `raise_for_relay_error(...)` while legacy callers keep `{ "ok": False, "error": ... }` compatibility |
| `bidar_core.net` | URL sanitizer, env/config proxy precedence, explicit direct proxy dict (`{"http": None, "https": None}`), bounded subprocess runner, home dir resolution | Zero dependency on `battery_notifier`; supports `BIDAR_HOME` -> `BATTERY_NOTIFIER_HOME` -> `~/.config/bidar` with automatic fallback to `~/.config/battery-music-notifier` |
| `bidar_core.transport` | Pooled `requests.Session` transport, route-sticky fallback, per-route PySocks check, bounded jittered retry on idempotent `GET` transient failures (`Timeout`, `ConnectionError`, HTTP `502`/`503`/`504`) | Fixes gap where `get_snapshot()` and `admin_*()` bypassed proxy fallback; eliminates per-poll TLS handshake overhead; tracks telemetry (`TransportStats`) |
| `bidar_core.client` | Unified `RelayClient` covering registration, 6-digit pairing, device identity headers (`X-Device-Name`, `X-Device-Platform`), alerts/events, snapshots, arm/disarm challenges, PIN setup, personal Telegram opt-in, admin | First-class methods (`pair_generate`, `pair_link`, `delete_snapshot`, `notify_setup`, `notify_clear`, `set_alarm_pin`, `health`) eliminate ad-hoc `._post(...)` calls |
| `bidar_core.framing` | 4-byte big-endian length-prefixed JSON wire protocol (`MAX_FRAME_BYTES = 1 MiB`) | Shared between `sms_client.py` and future LAN/mesh extensions (`Clipboard`, `Drop`, `KVM`) |

---

## 3. Phased Rename & Backward-Compatibility Plan

### Phase 1 — Shared Core Extraction & Dual Entry Points (Implemented Now, Non-Breaking)
- Add top-level `bidar_core/` package with zero imports from `battery_notifier/`.
- Keep `battery_notifier.worker_client.WorkerClient` as a thin subclass of `bidar_core.RelayClient`, preserving constructor args, route-fallback attributes, and unit-test patch targets.
- Update `pyproject.toml` to ship both `bidar_core*` and `battery_notifier*` and expose `bidar` / `bidar-gui` alongside `battery-music` / `battery-music-gui`.
- Support `BIDAR_HOME` while seamlessly honoring existing `BATTERY_NOTIFIER_HOME` / `~/.config/battery-music-notifier` installs so no existing device loses tokens or pairing.

### Phase 2 — GitHub Repository & Brand Surface Cutover
1. **GitHub Settings -> Rename repository:** `battery-music-notifier` -> `bidar`.
   *(GitHub automatically redirects old web and git clone URLs until a conflicting repo is created.)*
2. **Local & CI remotes:**
   - Update clone URLs in `README.md`, `docs/`, issue templates, and `pyproject.toml` `[project.urls]`.
   - Keep `.github/workflows/android-build.yml` artifact name transition documented (`bidar-debug` / `battery-music-notifier-debug`).
3. **Worker & Relay URLs (Non-Breaking Dual Aliasing):**
   - Keep `https://battery-relay.sthidontknow.workers.dev` active indefinitely for existing mobile APKs and installed desktop clients.
   - Optionally bind a custom domain (`relay.bidar.<domain>`) to the **same** Cloudflare Worker deployment, so old and new endpoints share D1/R2 state seamlessly.
4. **Android Companion (`android/`):**
   - Display label (`app_name`) can immediately update to **BIDAR** / **BIDAR Guard**.
   - Keep `applicationId` stable (`com.samanghorayshi.batterynotifier`) during Phase 2 so existing sideloaded APKs upgrade in-place without losing AndroidKeyStore EC P-256 hardware disarm keys!

### Phase 3 — Standalone SDK & Multi-Product Workspace
- Split/publish `bidar-core` cleanly (PyPI package `bidar-core` + optional app packages `bidar-guard`, `bidar-connect`).
- Extend Cloudflare Worker (`worker/worker.js`) with a small typed encrypted-mailbox endpoint (`/api/box/push`, `/api/box/pull`) so ciphertext payloads from **BIDAR Connect** and sibling apps share the exact same pairing/auth/rate-limit/R2 infrastructure without leaking plaintext to Cloudflare.

---

## 4. Product Brainstorm on Top of `bidar-core` & `BIDAR Relay`

The core primitive you actually built is **a zero-account, censorship-resilient, paired-device coordination fabric**:
> **6-digit ephemeral pairing + SHA-256 hashed bearer tokens + hardware-backed ECDSA challenge/response + device heartbeat registry + D1 hot state + auto-expiring R2 binary cache + automatic proxy/direct fallback.**

Projects that exploit those exact strengths cleanly:

### Tier 1 — Highest Synergy (Shares 80%+ of Existing Stack)

1. **BIDAR Connect (Encrypted SMS / Call / OTP Triage Mirror)** — *Already specced in `docs/bidar-connect-sms.md`*
   - **Reuses:** `bidar_core.framing` on LAN (`:8100`), `RelayClient` E2E boxes when remote, existing 6-digit pairing, `redact.py` OTP stripper before AI summarization.
   - **Why it wins:** Works behind VPNs/CGNAT/iranian ISP throttling via proxy fallback; zero plaintext on Cloudflare.

2. **BIDAR Drop & Clip (E2E Clipboard & Ephemeral File Handoff)**
   - **Reuses:** Short-lived R2 blob lifecycle (`upload_snapshot` / `pruneSnapshots` TTL model) + `pair_generate`/`pair_link` + client-side NaCl/AES-GCM encryption (key exchanged during pairing!).
   - **Why it wins:** Instant cross-OS text/photo/small-file teleportation between Windows, Linux, Termux, and Android without Google Drive, Telegram Saved Messages, or public pastebins. Auto-nukes blobs after single download or TTL.

3. **BIDAR Presence & Dead-Man Switch (Laptop / Homelab / Elder Check-In)**
   - **Reuses:** `devices.last_seen` heartbeats, `SEND/CLEAR` alert state machine, opt-in Telegram escalation (`user_notify`), `THIEF_ALERT`-style non-throttled emergency lane.
   - **Why it wins:** Lightweight watchdog daemon (`bidar watch`) on VPS, NAS, Raspberry Pi, or traveler laptop that raises mobile alarm / Telegram alert if a node stops checking in, disk hits critical temperature, or SSH brute-force spikes.

### Tier 2 — Developer & Security Utilities

4. **BIDAR Approve (Phone-Biometric `sudo` / Deploy / Secrets Unlock)**
   - **Reuses:** `/api/arm/challenge` + AndroidKeyStore P-256 fingerprint signing (`set_disarm_key` + `ECDSA Verify` in Worker!).
   - **Why it wins:** Use your phone's hardware fingerprint sensor to approve sensitive terminal actions (`sudo` PAM helper, production deploy script, `.env` decrypt, WireGuard key unlock) from Windows/Linux CLI via a 120-second relay challenge. Zero cloud identity provider required.

5. **BIDAR Wake / Remote Command Envelope (NAT-Free Home PC Control)**
   - **Reuses:** Existing command polling (`poll` -> state transitions) + challenge signature verification (so only your hardware-signed phone command can trigger actions on the desktop daemon).
   - **Why it wins:** Trigger safe allowlisted actions on a sleeping/firewalled machine behind CGNAT (lock screen, sleep/hibernate, mute mic, toggle hotspot/VPN, grab status screenshot) with cryptographic phone-key authorization rather than opening inbound ports.

6. **BIDAR Cam / Tiny Edge NVR**
   - **Reuses:** Existing webcam capture (`intruder_guard.py`), R2 bounded burst storage (`MAX_SNAPSHOTS_PER_USER` + TTL cleanup), phone-side snapshot viewer (`get_snapshot`).
   - **Why it wins:** Instant motion/door/desk-watcher using any spare webcam or old Android phone over proxy-resilient Cloudflare R2 cache without monthly cloud NVR subscriptions.

### Recommended Build Sequence
1. **Finish `bidar-core`** (this milestone: pooled transport, unified pairing/PIN/notify methods, typed errors, tests).
2. **Add generic E2E envelope slot (`/api/box`) to `BIDAR Relay`** (`worker/worker.js` + `relay-node/`) — unlocks **BIDAR Connect** + **BIDAR Drop** + **BIDAR Approve** on one shared backend.
3. **Ship BIDAR Connect (SMS)** -> highest daily personal utility.
4. **Ship BIDAR Approve (Hardware Fingerprint CLI Gate)** -> uniquely differentiates the portfolio using the P-256 WebCrypto challenge/response engine already proven in production.
