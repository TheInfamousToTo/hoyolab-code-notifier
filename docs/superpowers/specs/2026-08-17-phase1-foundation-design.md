# Phase 1 — Foundation Design

**Date:** 2026-08-17
**Status:** Approved

## Purpose

`app.py` (869 lines, single file) currently persists state as two hand-written
JSON files with no locking, has no authentication on its web UI/API, runs its
background checker on a raw `threading.Thread` with no overlap protection,
and phones home to a third-party stats backend by default. This spec
addresses all of that as one coordinated foundation rework, since the pieces
are interdependent (auth needs the package split; the scheduler swap touches
the same call sites the SQLite migration touches).

This is a prerequisite for Phase 3 (auto-redemption, which will store
HoYoLab account credentials) — that phase must not ship against an
unauthenticated, JSON-file-backed app.

## Scope

In scope: data layer migration to SQLite, shared-token auth, APScheduler-based
checker, package restructuring, opt-in telemetry, CI test gate, and the
correctness bugs that are naturally fixed by these changes.

Out of scope: UI visual redesign (separate spec, to follow), Phase 3
auto-redemption, Phase 4 distribution/packaging (separate spec).

## 1. Data Layer (SQLite)

Replaces `data/config.json` + `data/sent_codes.json` with a single
`data/app.db` SQLite file (path overridable via `DB_PATH` env var).

### Schema (`app/schema.sql`)

```sql
CREATE TABLE config (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    check_interval INTEGER NOT NULL DEFAULT 300,
    timezone TEXT NOT NULL DEFAULT 'UTC',
    telemetry_enabled INTEGER NOT NULL DEFAULT 0,
    auth_token_hash TEXT,
    flask_secret_key TEXT NOT NULL,
    schema_version INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE webhooks (
    id TEXT PRIMARY KEY,           -- uuid4
    name TEXT NOT NULL,
    url TEXT NOT NULL,
    games_json TEXT NOT NULL       -- {"genshin": true, "starrail": false, ...}
);

CREATE TABLE codes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    game TEXT NOT NULL,
    code TEXT NOT NULL,            -- normalized uppercase at insert time
    rewards_json TEXT,
    expiration TEXT,               -- ISO 8601 UTC, nullable
    discovered_at TEXT NOT NULL,   -- ISO 8601 UTC
    UNIQUE(game, code)
);

CREATE TABLE deliveries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    code_id INTEGER NOT NULL REFERENCES codes(id) ON DELETE CASCADE,
    webhook_id TEXT NOT NULL REFERENCES webhooks(id) ON DELETE CASCADE,
    status TEXT NOT NULL,          -- 'success' | 'failed'
    attempted_at TEXT NOT NULL,
    error TEXT,
    UNIQUE(code_id, webhook_id, status) -- allow retry rows, not duplicate successes
);
```

### Access pattern

`app/db.py` is a thin DAO: plain functions (`get_webhooks()`, `add_webhook()`,
`record_delivery()`, `unsent_deliveries_for_game(game)`, etc.) wrapping raw
`sqlite3` with `PARSE_DECLTYPES` off and manual ISO string handling. No ORM —
the schema is small and stable enough that SQLAlchemy would be pure overhead.
WAL mode enabled (`PRAGMA journal_mode=WAL`) so the Flask request threads and
the APScheduler job thread don't block each other on reads.

### Migration on startup

If `DB_PATH` doesn't exist but the legacy `CONFIG_PATH`/`CODES_PATH` JSON
files do:

1. Create the DB, apply schema.
2. Import `config.json` → `config` row (check_interval, timezone). No auth
   token exists in old configs, so `auth_token_hash` stays NULL (auth
   disabled, matching current behavior).
3. Import each webhook → new UUID assigned, `games_json` copied.
4. Import each sent code (from `sent_codes.json`, normalizing to uppercase)
   → `codes` row, expiration copied from `code_expiration_data` if present.
5. **For every migrated code, insert a synthetic `success` delivery row for
   every currently-configured webhook that has that game enabled.** This is
   the critical step: without it, the new per-webhook delivery tracking
   would see all history as "undelivered" to all webhooks and re-blast
   everything on first run.
6. Rename `config.json` → `config.json.bak`, `sent_codes.json` →
   `sent_codes.json.bak`. Log exactly what was migrated (counts).

### Delivery / retry logic (replaces global "sent codes" list)

`check_and_notify()` per game:
1. Fetch codes from the upstream API, normalize case.
2. Upsert any new codes into `codes` (ignore existing via `UNIQUE(game,code)`).
3. For each webhook with this game enabled, find codes for this game that
   have **no `success` delivery row for that webhook** and are not already
   expired. Send to those. Record a `deliveries` row (`success` or `failed`)
   per attempt.

This means a webhook that was down when a code dropped picks it up on the
next cycle automatically, without re-notifying webhooks that already
succeeded — fixing the current all-or-nothing behavior.

### Cleanup job

A daily APScheduler job deletes `codes` rows where
`expiration < now - 30 days`, or where `expiration IS NULL AND
discovered_at < now - 90 days`. `ON DELETE CASCADE` removes their
`deliveries` rows too. Prevents unbounded growth (current bug: nothing ever
prunes `sent_codes.json`).

## 2. Auth (`app/auth.py`)

- **Optional but visible.** No token configured (no `AUTH_TOKEN` env var, none
  set via UI) → app runs unauthenticated as it does today, but logs a loud
  startup warning and the UI shows a persistent dismissable-per-session
  banner: "⚠️ No authentication configured — restrict network access or set
  a token in Settings." Preserves today's zero-friction `docker-compose up`
  while making the risk visible instead of silent.
- **Token configured** → stored as `sha256` hex digest in
  `config.auth_token_hash`. `AUTH_TOKEN` env var takes precedence over a
  UI-set token and is never persisted to the DB (so it can be rotated by
  redeploying).
- **Login:** `POST /api/auth/login {token}` → `hmac.compare_digest(sha256(token), stored_hash)`
  → on success, sets a signed HttpOnly `session` cookie (Flask session,
  signed with `config.flask_secret_key`, generated once with `secrets.token_hex(32)`
  and persisted so sessions survive restarts). 30-day expiry.
- **Enforcement:** `before_request` hook on all `/api/*` routes except
  `/api/auth/login` checks: valid session cookie, OR `Authorization: Bearer
  <token>` header (constant-time compared) — so `curl`/automation still
  works without a browser session.
- **URL masking (fix #9):** `GET /api/webhooks` and `GET /api/config` return
  webhook URLs masked (`https://discord.com/api/webhooks/123456.../AbC...xyz`).
  The full URL is only ever returned in the response to the `POST`/`PUT` that
  set it, never on subsequent GETs.
- **SSRF fix (fix #10):** `/api/test-webhook`'s `webhook_url` body param is
  validated against `^https://(discord|discordapp)\.com/api/webhooks/` before
  any outbound request; reject with 400 otherwise.

## 3. Scheduler (`app/scheduler.py`)

APScheduler (`BackgroundScheduler`) replaces the raw `threading.Thread` loop.

- `check_and_notify` job registered with `max_instances=1` — overlapping runs
  are structurally impossible, fixing the current double-notify bug.
- `/api/check-now` calls `scheduler.get_job('check_and_notify').modify(next_run_time=now)`
  instead of spawning a second thread. If a run is already in progress,
  APScheduler's `max_instances=1` means the trigger is skipped; the endpoint
  returns `{"success": false, "message": "Check already in progress"}` in
  that case (detected via a simple in-progress flag set/cleared around the
  job body, since APScheduler doesn't expose "is running" directly).
- Cleanup job (Section 1) registered as a second daily job on the same
  scheduler instance.
- Interval changes from `/api/config` reschedule the existing job
  (`job.reschedule(trigger='interval', seconds=new_interval)`) rather than
  requiring a restart.

## 4. Package structure

```
app/
  __init__.py   # Flask app factory, route registration
  db.py         # schema.sql loader, DAO functions, WAL setup
  schema.sql
  scheduler.py  # APScheduler setup, check_and_notify, cleanup job
  discord.py    # embed building, webhook posting, mascot/color data
  auth.py       # token hashing, session cookie, before_request guard
  games.py      # GAMES_DATA, fetch_codes(), expiration parsing
templates/
  index.html    # unchanged in this phase (UI redesign is a separate spec)
tests/
  conftest.py   # tmp_path DB fixture, Flask test client fixture
  test_db.py    # schema, migration, delivery/retry logic
  test_discord.py  # embed formatting, mascot selection, SSRF validation
  test_api.py   # auth gate, webhook CRUD, config endpoints
requirements.txt
requirements-dev.txt   # pytest
```

`app.py` at repo root becomes a thin entrypoint (`from app import create_app;
app = create_app()`) so `gunicorn app:app` keeps working unchanged in the
Dockerfile/CMD.

## 5. Telemetry (fix #11)

- `config.telemetry_enabled` defaults to `0` (opt-in).
- Statistics dashboard (total codes, weekly/monthly counts, frequency chart)
  computed from local SQLite queries (`codes` + `deliveries` tables) by
  default — no dependency on the remote backend for the dashboard to work.
- If a user opts in via Settings, discovered codes POST to
  `hoyolab-backend.satrawi.com` exactly as today, additionally to the local
  computation.
- README gets a "Telemetry" section stating exactly what's sent (game, code,
  rewards, expiration) and how to enable it.

## 6. CI (fixes #15, #16)

- New `.github/workflows/test.yml`: runs `pip install -r requirements.txt -r
  requirements-dev.txt && pytest` on push and PR.
- `.github/workflows/docker-build.yml`'s `build-and-push` job gets `needs:
  test` — a failing test blocks the Docker image publish. Closes the gap
  where Dependabot version bumps currently ship straight to Docker Hub with
  zero verification.
- `create-release.yml`'s changelog step still falls back gracefully since no
  `CHANGELOG.md` exists yet (unchanged in this phase; out of scope).

## 7. Bundled correctness fixes

Folded into the modules above, not separate work items:

- Drop `pytz` dependency; use stdlib `zoneinfo` (Python 3.13 base image
  already has it). Fixes stale timezone data (#6).
- Replace all `datetime.utcnow()` calls with `datetime.now(timezone.utc)`
  (#7) — fixes deprecation warnings and produces properly offset-aware ISO
  timestamps for Discord embeds.
- Fix naive/aware datetime mismatch between expiration status computation
  and Discord formatting (#5) by always storing and comparing
  timezone-aware UTC datetimes; conversion to the user's configured timezone
  happens only at display time.
- Code case normalization (#1) happens once, at the point a code is first
  inserted into the `codes` table — eliminates the upper/raw mismatch bug
  entirely by construction (no separate fix needed elsewhere).

## Testing strategy

- `test_db.py`: schema creation, JSON→SQLite migration (including the
  synthetic-delivery-row backfill), delivery/retry selection logic, cleanup
  job pruning.
- `test_discord.py`: embed structure per game, mascot/color selection, SSRF
  URL validation (rejects non-Discord URLs).
- `test_api.py`: auth gate behavior (no token configured vs configured),
  webhook CRUD via UUID routes, URL masking on GET, config update
  validation.
- Outbound HTTP (`requests.post` to Discord/upstream API) mocked via
  `unittest.mock.patch` — no live network calls in tests.

## Migration/compatibility notes for users

- Existing `docker-compose.yml`/`docker-compose.local.yml` volume mounts
  (`./data:/app/data`) continue to work unchanged — `app.db` lives in the
  same mounted directory as the old JSON files.
- No `AUTH_TOKEN` set → behaves exactly as before (unauthenticated), just
  with a visible warning now.
- `CONFIG_PATH`/`CODES_PATH` env vars remain meaningful only as the source
  paths for one-time migration; a new `DB_PATH` env var (default
  `/app/data/app.db`) is the primary going forward.
