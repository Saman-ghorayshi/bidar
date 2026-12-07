# Security Model, Thief Catcher & Intruder Guard

For the cryptographic, token-storage, and server-side privacy contract, see [SECURITY.md](../SECURITY.md). This guide covers the physical theft, intrusion, and remote arm/disarm security features.

---

## Thief Catcher

Arms the charger monitor. If the charger is unplugged while armed, an alarm fires immediately through all configured channels.

**How it works:**
1. Plug in your charger
2. Run `battery-music arm` (default mode: both local + relay)
3. 3-second grace period (avoids false triggers)
4. Battery is re-read **after** the grace period to get the true initial state (no blind spot if unplugged during grace)
5. If charger is unplugged -> alarm screams on phone + laptop
6. If charger is re-plugged -> local alarm stops (relay THIEF_ALERT requires PIN gate or paired device clear)
7. Press `Ctrl+C` to disarm

**Modes:**
- `--mode local`: Alarm plays on the phone itself (loud siren)
- `--mode relay`: Alarm goes to worker, laptop picks it up and screams
- `--mode both`: Both at once (default). If no worker is configured, falls back to local socket automatically.
- `--mode telegram`: Cloud-only alert via Telegram bot description

**`--force` flag:** Arms even if not currently charging. Monitors for the plug-to-unplug transition.

**THIEF_ALERT safety guarantee:** The worker never rate-limits `THIEF_ALERT` per user (only a 120/min per-IP guard). Even if a device was polling heavily, an unplug alert always gets through.

---

## Intruder Guard (v2.1+)

The laptop-side counterpart to Thief Catcher: if someone tries and fails to sign in to your Windows account while the guard is armed, it grabs a webcam burst, uploads a snapshot through the relay, and fires `THIEF_ALERT` — so your paired phone rings and can pull the photo.

**Setup:**
1. Install the camera extra: `pip install -e ".[guard]"` (`opencv-contrib-python-headless`)
2. On the worker side: create the R2 bucket and run the migration:
   ```bash
   npx wrangler r2 bucket create battery-snapshots
   npx wrangler d1 execute DB --file=worker/migration_snapshots.sql --remote
   ```
3. Arm from an **administrator** terminal: `battery-music guard` (or `battery-music guard-autostart` for Task Scheduler startup).

**How it works:**
1. Watches the Windows Security log for Event 4625 (failed sign-in) every 5s
2. A new event after arming -> captures a 3-frame burst ~1.5s apart (`burst_count`, `burst_interval`), ships as a montage JPEG (~30-60 KB)
3. `POST /api/snapshot` (token auth, 150 KB cap, magic-byte checked, newest 3 kept per account, 24h TTL)
4. `THIEF_ALERT` carries `snapshot_id`; `/api/poll` returns `snapshot_id` / `snapshot_url`
5. Any device on the account fetches the photo with `GET /api/snapshot/{id}`

**Guardrails:** 90 s cooldown and max 5 uploads/hour, so hammering the lock screen cannot fill the bucket. Without admin rights, a camera, or opencv, the guard degrades to watch-only and logs why. Snapshots are only readable by the account's own tokens — there is no public URL.

### Face Verdict, Liveness & Auto-Lock (v2.2–v2.4)

With a face model enrolled (`battery-music guard-enroll`):
1. The model is saved **locally** and DPAPI-encrypted (`face_model.enc`) — encodings never leave the laptop.
2. Guard fires -> webcam burst -> verdict:
   - **owner** (with eye-region movement across burst) -> stand down silently
   - **spoof suspected** (LBPH matches owner, but eye region is pixel-static across frames) -> lock + siren + alert
   - **unknown / no face / covered webcam** -> lock workstation (`LockWorkStation`), local siren (5-min safety cap), snapshot + `THIEF_ALERT`
3. `guard_siren` / `guard_autolock` in `config.toml` can disable either action.

---

## Real-Time Delivery to Your Phone

- **Armed watcher (default):** while armed, the Android app's foreground service polls the relay every ~4 s. A `THIEF_ALERT` raised anywhere on the account lands on the phone as a max-priority notification with the local siren and a Silence button.
- **Telegram push (opt-in, app can be closed):** register your own bot via `/api/notify/setup`. The relay DMs your bot on `THIEF_ALERT`, attaching the intruder photo. Opt out anytime with `/api/notify/clear`.

---

## Remote Arm/Disarm, Pass & Biometric Key (v2.3–v2.4)

The armed state lives on the relay, so **any paired device controls the whole system**:

- **Arming is always free. Disarming — from any device — demands verification** when a disarm pass and/or biometric key is configured.
- **Shared pass (`disarm_hash`):** stored only as a SHA-256 hash on the worker (no plaintext, no recovery backdoor). Protected by a **D1-backed 5 attempts/min shield** (`pair_fails` table) so rate limits hold across Cloudflare isolates.
- **Phone fingerprint key (`disarm_pubkey`):** Android generates an EC P-256 key inside `AndroidKeyStore`, gated by your fingerprint; only the SPKI public half is uploaded. Disarming signs a single-use 120 s challenge (`/api/arm/challenge`); the relay verifies it with WebCrypto.
- **Credential takeover protection:**
  - Enrolling or replacing `disarm_pubkey` requires `pass_code` whenever `disarm_hash` is set, and is locked while armed/alert active on biometric-only accounts.
  - Changing `alarm_pin_hash` (`/api/pin/setup`) is locked while `armed == 1` or `alert_active == 1` unless `pass_code` is verified.
- **Quiet-hours auto-arm:** `battery-music quiet-arm 23:00-07:00` auto-arms nightly; `--auto-disarm` stores the pass DPAPI-encrypted on disk for morning disarm.

---

## Who Can Silence What

| Action | Stops | Who can do it |
|---|---|---|
| Phone lock-screen **Silence** | the phone's own siren only | anyone holding the phone — a thief with your locked phone cannot clear the whole system |
| Phone **STOP ALARM EVERYWHERE** | clears the relay account state (stops laptop relay, guard siren, phone siren) | only someone with the phone unlocked, inside the app |
| Laptop fullscreen **Alarm PIN Gate** | clears the origin `THIEF_ALERT` via `gate_pin` (5/min D1 limit) and stops the siren | owner proving face match or `alarm_pin` at the laptop |
| Automatic caps | any local siren stops itself after 5 min | safety valve |
