<p align="center">
  <img src="docs/assets/hero.svg" alt="Battery Music Notifier" width="880">
</p>

<p align="center">
  <b>Your laptop screams when your phone is stolen.<br>
  Your phone screams when someone touches your laptop.</b>
</p>

<p align="center">
  <a href="#quick-start"><img alt="platform" src="https://img.shields.io/badge/platform-Windows%20%7C%20macOS%20%7C%20Linux%20%7C%20Android-2ea44f"></a>
  <a href="https://github.com/Saman-ghorayshi/battery-music-notifier/actions/workflows/test.yml"><img alt="tests" src="https://github.com/Saman-ghorayshi/battery-music-notifier/actions/workflows/test.yml/badge.svg"></a>
  <a href="https://github.com/Saman-ghorayshi/battery-music-notifier/actions/workflows/android-build.yml"><img alt="apk" src="https://github.com/Saman-ghorayshi/battery-music-notifier/actions/workflows/android-build.yml/badge.svg"></a>
  <img alt="backend" src="https://img.shields.io/badge/backend-Cloudflare%20Workers%20%2B%20D1%20%2B%20R2-f0883e">
  <a href="LICENSE"><img alt="license" src="https://img.shields.io/github/license/Saman-ghorayshi/battery-music-notifier"></a>
</p>

---

## See it work

| Thief Catcher (phone) | Intruder Guard (laptop) | Pair in 30 seconds |
|---|---|---|
| ![](docs/assets/demo_thief.gif) | ![](docs/assets/demo_intruder.gif) | ![](docs/assets/demo_pair.gif) |

<p align="center">
  <img src="docs/assets/flow.svg" alt="architecture" width="880">
</p>

**What actually happens, in one paragraph:** every device joins one relay
account (6-digit pairing, hashed tokens only). Arm it once, from any device.
Pull your phone's charger and the phone **and** laptop scream in seconds.
Type a wrong password on your laptop and the webcam takes one look, compares
it against your DPAPI-encrypted face model -- **not you = instant lock, siren,
snapshot**, and your phone shows you the intruder's face. Everything crosses a
tiny Cloudflare Worker (D1 + R2 on the free tier), with an opt-in Telegram
channel that DMs you the photo even when every app is closed. Disarming from
anywhere demands your **disarm pass** or **phone fingerprint key** (hash/SPKI-only,
5 guesses/minute, no backdoor).

---

## Quick Start

### Laptop (Windows / macOS / Linux)

```bash
pip install -e ".[gui,audio]"        # or download battery-music-gui.exe from Releases
battery-music init                   # wizard: sound, relay, disarm pass
battery-music guard-enroll           # teach it your face (DPAPI-encrypted, local)
battery-music guard                  # arm the intruder guard (admin terminal)
```

Launch the Desktop GUI (battery ring, Thief Catcher toggle, QR pairing, settings editor, diagnostics):

```bash
battery-music-gui                    # or: python -m battery_notifier.gui.app
```

### Phone (Android / Termux)

- **Native Android App:** install the APK from the latest green [android-build](https://github.com/Saman-ghorayshi/battery-music-notifier/actions/workflows/android-build.yml) run, pair with the 6-digit code from `battery-music pair`, and complete the *Finish setup* checklist (notifications, battery optimization, fingerprint key / pass).
- **Termux:**
  ```bash
  pkg update && pkg upgrade -y && pkg install python termux-api mpv git -y
  git clone https://github.com/Saman-ghorayshi/battery-music-notifier.git
  cd battery-music-notifier && pip install -e .
  termux-wake-lock && battery-music arm
  ```

---

## What's Inside

| Feature | What it does |
|---|---|
| **Battery Notifier** | Phone crosses your charge threshold -> laptop plays your music |
| **Thief Catcher** | Charger pulled while armed -> both devices scream immediately |
| **Intruder Guard** | Failed Windows logon -> face verdict + liveness -> lock + siren + R2 snapshot |
| **Native Android App** | Kotlin + Jetpack Compose + WorkManager + AndroidKeyStore fingerprint disarm |
| **Desktop GUI** | pywebview + pystray local app with comment-preserving `config.toml` editor |
| **Cloud & Self-Hosted Relay** | Cloudflare Worker (D1 + R2) or self-hosted Node.js + PostgreSQL (`relay-node/`) |
| **Censorship & Proxy Resilience** | Auto-detects v2rayN / Clash / Hiddify proxies via handshake, supports `direct` mode & custom domains |
| **Privacy & Auth** | SHA-256 hashed tokens only, local DPAPI secrets, D1 brute-force shields, no analytics |

---

## Platforms

| Platform | Status | Notes |
|---|---|---|
| **Windows** | Full app + GUI + `.exe` | Intruder Guard (Event 4625 + DPAPI + LockWorkStation) |
| **macOS / Linux** | Full CLI + GUI | GUI requires `pywebview` GTK/Qt/Cocoa deps |
| **Android (Native)** | Shipped Compose APK | Pairing, armed foreground watcher, snapshots, biometric disarm |
| **Android (Termux)** | Full CLI + Thief Catcher | Use `termux-wake-lock` to keep background watcher alive |
| **iPhone** | Shortcuts workaround | iOS Shortcuts Automation can POST to `/api/alert` |

---

## Behind Censorship / VPN

The relay uses plain HTTPS to Cloudflare and auto-probes local proxy clients (`12334`, `10808`, `10809`, `7890`, `2080`, `1080`, `1081`) with protocol handshakes (`HTTPS_PROXY` env vars and `proxy_url = "direct"` are also respected). Run `battery-music doctor` for a live per-tier check. See [docs/PROXY_AND_CENSORSHIP.md](docs/PROXY_AND_CENSORSHIP.md).

---

## Documentation

- [Security Model, Thief Catcher & Intruder Guard](docs/SECURITY_MODEL.md) and [SECURITY.md](SECURITY.md)
- [Proxy, VPN & Censorship Resilience](docs/PROXY_AND_CENSORSHIP.md)
- [Cloudflare Worker & HTTP API Reference](docs/WORKER_API.md) (and [worker/README.md](worker/README.md) / [relay-node/README.md](relay-node/README.md))
- [CLI Commands, Connection Tiers & Scenarios](docs/CLI_AND_SCENARIOS.md)
- [Android App Guide](docs/android/)
- [BIDAR Brand Plan, Shared Core (`bidar_core`) & Product Roadmap](docs/REBRAND_AND_ARCHITECTURE.md)

---

## Development & Tests

```bash
pip install -e ".[dev]"
pytest -q                            # offline unit suite (deselects -m live by default)
node --test worker/worker.test.mjs   # Cloudflare Worker unit tests (Node 22+)
```

---

## License

[MIT](LICENSE)
