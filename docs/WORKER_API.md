# Worker Relay & API Reference

## Cloudflare Worker Deployment

### Hosted (Default)

Deploy on Cloudflare Workers (free tier: 100k req/day, D1 + R2):

```bash
cd worker/
npx wrangler d1 create battery-relay-db
# Copy database_id into wrangler.toml
npx wrangler d1 execute battery-relay-db --file=schema.sql --remote
npx wrangler r2 bucket create battery-snapshots
npx wrangler secret put ADMIN_KEY
npx wrangler deploy
```

Upgrading an existing deployment? Check `worker/README.md` and run the relevant `worker/migration_*.sql` files against your D1 database. Then set `DEFAULT_WORKER_URL` in `battery_notifier/config.py` (or enter it in `battery-music init`).

### Self-Hosted Alternatives

- **Node.js + PostgreSQL (`relay-node/`):** drop-in API-compatible server with optional Redis rate-limit counters and Docker Compose (`relay-node/README.md`).
- **Self-hosted Cloudflare Worker (`worker/self-hosted/`):** same `worker.js` with `RATE_LIMIT_ENABLED = "false"`.

### Custom Domain

```bash
battery-music domain example.com
```
Sets `https://battery-relay.example.com` as your relay URL; add the route under Cloudflare Worker -> Settings -> Domains & Routes.

---

## Worker HTTP API

| Endpoint | Method | Auth | Description |
|---|---|---|---|
| `/api/register` | POST | none | Register device, returns plaintext token once (SHA-256 stored) |
| `/api/pair/generate` | POST | Bearer | Mint single-use 6-digit pairing code (5-min TTL) |
| `/api/pair/link` | POST | none | Exchange 6-digit code for linked token (D1 10/min per-IP shield) |
| `/api/ping` | POST | Bearer | Heartbeat + device registry update |
| `/api/alert` | POST | Bearer | Send alert (`THIEF_ALERT` bypasses per-user limit; 120/min per-IP cap) |
| `/api/clear` | POST | Bearer | Clear alert (origin `THIEF_ALERT` requires `gate_pin`, 5/min D1 limit) |
| `/api/poll` | GET | Bearer | Poll alert state, `armed`, `has_pass`, `has_key`, `snapshot_id`, `other_devices` |
| `/api/snapshot` | POST | Bearer | Upload intruder JPEG/PNG (150 KB decoded cap, R2-backed) |
| `/api/snapshot/{id}` | GET | Bearer | Fetch snapshot (own account only) |
| `/api/snapshot/delete` | POST | Bearer | Delete snapshot from D1 + R2 |
| `/api/notify/setup` | POST | Bearer | Store per-account opt-in Telegram `bot_token` + `chat_id` |
| `/api/notify/clear` | POST | Bearer | Remove Telegram push credentials |
| `/api/pin/setup` | POST | Bearer | Store `alarm_pin_hash` (locked while armed/alert active unless pass verified) |
| `/api/pass/setup` | POST | Bearer | Set or rotate `disarm_hash` (5/min D1 limit on `current_pass_code`) |
| `/api/key/setup` | POST | Bearer | Enroll/replace EC P-256 SPKI `disarm_pubkey` |
| `/api/arm/challenge` | GET | Bearer | Mint single-use 120 s challenge for biometric disarm |
| `/api/arm` | POST | Bearer | Arm (free) or disarm (`key_sig` or `pass_code` when configured) |
| `/admin` | GET | session | HTML Admin Dashboard |
| `/admin/login` | POST | none | Authenticate with `ADMIN_KEY` secret (5/min IP limit) |
| `/admin/stats` | GET | session | Aggregate stats + recent users (excludes token columns) |
| `/admin/ban` / `/admin/unban` | POST | session | Ban or unban a `user_id` (`403 banned` on poll/alert) |
| `/admin/broadcast` | POST | session | Force-set alert for all non-banned users |
| `/admin/clear-all` | POST | session | Clear all active alerts |
| `/` or `/health` | GET | none | Generic `"OK"` health check |
| `/privacy` | GET | none | Plain-language privacy notice |

---

## Admin CLI & Dashboard

`ADMIN_KEY` must be configured via `wrangler secret put ADMIN_KEY` (minimum 10 chars; otherwise `/admin/login` returns 500).

```bash
battery-music admin stats
battery-music admin ban --user-id 42
battery-music admin unban --user-id 42
battery-music admin broadcast --alert-type TEST
battery-music admin clear
```
