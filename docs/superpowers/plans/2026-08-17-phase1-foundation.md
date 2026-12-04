# Phase 1 Foundation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the JSON-file-backed, unauthenticated, thread-based `app.py` with a package-structured app using SQLite (with per-webhook delivery tracking), optional shared-token auth, and APScheduler — with a pytest suite gating CI.

**Architecture:** `app.py` at the repo root is deleted. A new `app/` package holds `games.py` (upstream API + expiration logic, no I/O side effects beyond the HTTP call), `db.py` (SQLite schema + DAO, module-configured path), `discord.py` (embed building + webhook POSTs + SSRF-safe URL validation), `auth.py` (shared-token session auth), `scheduler.py` (APScheduler jobs wired to db/discord/games), and `__init__.py` (Flask app factory that wires everything together and exposes `app = create_app()` at module level so `gunicorn app:app` keeps working — `app:app` resolves to the `app` package's `__init__.py`, not a root-level file, avoiding a same-directory `app.py`/`app/` naming collision).

**Tech Stack:** Python 3.13, Flask 3.x, stdlib `sqlite3` (WAL mode, no ORM), APScheduler (new dependency), stdlib `zoneinfo` (replaces `pytz`), pytest + `unittest.mock` for tests (new dev-only dependency).

## Global Constraints

- No ORM — raw `sqlite3` + hand-written `schema.sql`, per the approved design.
- No new runtime dependency beyond `apscheduler`; drop `pytz` entirely.
- All webhook identifiers are UUID4 strings, not list indices.
- Codes are normalized to uppercase exactly once, at the point they're first written to the `codes` table (in `db.upsert_code`), via `games.normalize_code`.
- All stored/compared datetimes are timezone-aware UTC (`datetime.now(timezone.utc)`, never `datetime.utcnow()` or naive `datetime.now()`). Conversion to the user's configured timezone happens only at display/formatting time.
- Telemetry (`hoyolab-backend.satrawi.com`) defaults to **off** (`config.telemetry_enabled = 0`); the stats dashboard must work from local SQLite data with telemetry off.
- Auth is optional: no configured token → app runs unauthenticated (matches today's behavior) but logs a startup warning; a configured token gates all `/api/*` routes except `/api/auth/login`.
- No outbound HTTP calls in tests — mock `requests.post`/`requests.get` via `unittest.mock.patch`.
- `docker-compose.yml`'s existing `./data:/app/data` volume mount must keep working unchanged; `DB_PATH` defaults to `/app/data/app.db`, same directory as the legacy JSON files.
- Existing route paths and response shapes for endpoints not explicitly changed by the spec should stay stable to avoid gratuitous frontend breakage (the UI redesign is a separate, later spec).

---

## Task 1: Test infrastructure + `games.py`

**Files:**
- Create: `requirements-dev.txt`
- Create: `pytest.ini`
- Create: `app/__init__.py` (empty package marker for this task only — the factory is added in Task 7)
- Create: `app/games.py`
- Test: `tests/test_games.py`

**Interfaces:**
- Consumes: nothing (first task)
- Produces:
  - `games.GAMES_DATA: dict` — `{game_key: {"name": str, "api_url": str, "redeem_url": str}}`
  - `games.normalize_code(code: str) -> str`
  - `games.fetch_codes(game_key: str) -> list[dict]`
  - `games.parse_expiration_date(code_data: dict) -> datetime | None` (timezone-aware UTC or None)
  - `games.get_expiration_status(expiration_date: datetime | None) -> dict` — `{"status": str, "urgency": str, "text": str}`

- [ ] **Step 1: Create dev requirements and pytest config**

`requirements-dev.txt`:
```
pytest==8.3.4
```

`pytest.ini`:
```ini
[pytest]
testpaths = tests
python_files = test_*.py
```

- [ ] **Step 2: Create the package marker**

`app/__init__.py`:
```python
"""HoYoLab Code Notifier application package."""
```

- [ ] **Step 3: Write failing tests for `games.py`**

`tests/test_games.py`:
```python
from datetime import datetime, timezone
from unittest.mock import patch, MagicMock

from app import games


def test_normalize_code_uppercases_and_strips():
    assert games.normalize_code("  genshingift ") == "GENSHINGIFT"


def test_fetch_codes_returns_active_list_on_success():
    fake_response = MagicMock(status_code=200)
    fake_response.json.return_value = {"active": [{"code": "ABC123"}]}
    with patch("app.games.requests.get", return_value=fake_response) as mock_get:
        result = games.fetch_codes("genshin")
    assert result == [{"code": "ABC123"}]
    mock_get.assert_called_once()
    assert mock_get.call_args.args[0] == games.GAMES_DATA["genshin"]["api_url"]


def test_fetch_codes_returns_empty_list_on_non_200():
    fake_response = MagicMock(status_code=500)
    with patch("app.games.requests.get", return_value=fake_response):
        assert games.fetch_codes("genshin") == []


def test_fetch_codes_returns_empty_list_on_exception():
    with patch("app.games.requests.get", side_effect=ConnectionError("boom")):
        assert games.fetch_codes("genshin") == []


def test_fetch_codes_unknown_game_returns_empty_list():
    assert games.fetch_codes("not-a-game") == []


def test_parse_expiration_date_from_iso_string():
    result = games.parse_expiration_date({"expiration": "2026-12-31T23:59:00Z"})
    assert result == datetime(2026, 12, 31, 23, 59, tzinfo=timezone.utc)


def test_parse_expiration_date_from_unix_timestamp():
    result = games.parse_expiration_date({"expires": 1798761540})
    assert result.tzinfo is not None


def test_parse_expiration_date_missing_returns_none():
    assert games.parse_expiration_date({}) is None


def test_get_expiration_status_expired():
    past = datetime.now(timezone.utc).replace(year=2020)
    status = games.get_expiration_status(past)
    assert status["urgency"] == "expired"


def test_get_expiration_status_critical_under_48h():
    from datetime import timedelta
    soon = datetime.now(timezone.utc) + timedelta(hours=10)
    status = games.get_expiration_status(soon)
    assert status["urgency"] == "critical"


def test_get_expiration_status_unknown_when_none():
    status = games.get_expiration_status(None)
    assert status["status"] == "unknown"
```

- [ ] **Step 4: Run tests to verify they fail**

Run: `pytest tests/test_games.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'app.games'` (or `ImportError`).

- [ ] **Step 5: Implement `app/games.py`**

```python
"""Upstream code-API access and expiration-date logic. No storage side effects."""
import requests
from datetime import datetime, timezone
from dateutil import parser as date_parser

GAMES_DATA = {
    "genshin": {
        "name": "Genshin Impact",
        "api_url": "https://api.ennead.cc/mihoyo/genshin/codes",
        "redeem_url": "https://genshin.hoyoverse.com/en/gift?code=",
    },
    "starrail": {
        "name": "Honkai: Star Rail",
        "api_url": "https://api.ennead.cc/mihoyo/starrail/codes",
        "redeem_url": "https://hsr.hoyoverse.com/gift?code=",
    },
    "zenless": {
        "name": "Zenless Zone Zero",
        "api_url": "https://api.ennead.cc/mihoyo/zenless/codes",
        "redeem_url": "https://zenless.hoyoverse.com/redemption?code=",
    },
}

_EXPIRATION_FIELDS = ["expiration", "expires", "expire_date", "expiry", "valid_until", "end_date"]


def normalize_code(code: str) -> str:
    return (code or "").strip().upper()


def fetch_codes(game_key: str) -> list:
    game_data = GAMES_DATA.get(game_key)
    if not game_data:
        return []
    try:
        response = requests.get(
            game_data["api_url"],
            headers={"User-Agent": "HoyoLabCodeNotifier/1.0"},
            timeout=10,
        )
        if response.status_code != 200:
            print(f"API returned {response.status_code} for {game_key}")
            return []
        data = response.json()
        codes = data.get("active", [])
        return codes if isinstance(codes, list) else []
    except Exception as e:
        print(f"Error fetching codes for {game_key}: {e}")
        return []


def parse_expiration_date(code_data: dict):
    for field in _EXPIRATION_FIELDS:
        value = code_data.get(field)
        if not value:
            continue
        try:
            if isinstance(value, str):
                parsed = date_parser.parse(value)
            elif isinstance(value, (int, float)):
                parsed = datetime.fromtimestamp(value, tz=timezone.utc)
            else:
                continue
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            return parsed.astimezone(timezone.utc)
        except Exception:
            continue
    return None


def get_expiration_status(expiration_date) -> dict:
    if not expiration_date:
        return {"status": "unknown", "urgency": "normal", "text": "No expiration info"}

    now = datetime.now(timezone.utc)
    time_left = expiration_date - now

    if time_left.total_seconds() <= 0:
        return {"status": "expired", "urgency": "expired", "text": "Expired"}

    hours_left = time_left.total_seconds() / 3600

    if hours_left <= 48:
        if hours_left < 1:
            mins = int(time_left.total_seconds() / 60)
            return {"status": "expiring", "urgency": "critical", "text": f"Expires in {mins}m"}
        return {"status": "expiring", "urgency": "critical", "text": f"Expires in {int(hours_left)}h"}
    elif hours_left <= 72:
        return {"status": "active", "urgency": "soon", "text": f"Expires in {int(hours_left)}h"}
    else:
        return {"status": "active", "urgency": "normal", "text": f"Expires in {time_left.days}d"}
```

- [ ] **Step 6: Run tests to verify they pass**

Run: `pytest tests/test_games.py -v`
Expected: PASS (11 tests)

- [ ] **Step 7: Commit**

```bash
git add requirements-dev.txt pytest.ini app/__init__.py app/games.py tests/test_games.py
git commit -m "feat: add games.py with upstream API and expiration logic"
```

---

## Task 2: `db.py` core — schema, config, webhooks

**Files:**
- Create: `app/schema.sql`
- Create: `app/db.py`
- Create: `tests/conftest.py`
- Test: `tests/test_db.py`

**Interfaces:**
- Consumes: nothing new
- Produces:
  - `db.configure(path: str) -> None`
  - `db.get_connection() -> sqlite3.Connection` (row_factory = `sqlite3.Row`)
  - `db.init_db() -> None`
  - `db.get_config() -> dict` — keys: `check_interval, timezone, telemetry_enabled, auth_token_hash, flask_secret_key`
  - `db.update_config(**fields) -> None`
  - `db.list_webhooks() -> list[dict]` — each `{"id", "name", "url", "games"}` (`games` is a decoded dict)
  - `db.get_webhook(webhook_id: str) -> dict | None`
  - `db.add_webhook(name: str, url: str, games: dict) -> str` (returns new UUID)
  - `db.update_webhook(webhook_id: str, **fields) -> bool`
  - `db.delete_webhook(webhook_id: str) -> bool`

- [ ] **Step 1: Write `schema.sql`**

`app/schema.sql`:
```sql
CREATE TABLE IF NOT EXISTS config (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    check_interval INTEGER NOT NULL DEFAULT 300,
    timezone TEXT NOT NULL DEFAULT 'UTC',
    telemetry_enabled INTEGER NOT NULL DEFAULT 0,
    auth_token_hash TEXT,
    flask_secret_key TEXT NOT NULL,
    schema_version INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS webhooks (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    url TEXT NOT NULL,
    games_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS codes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    game TEXT NOT NULL,
    code TEXT NOT NULL,
    rewards_json TEXT,
    expiration TEXT,
    discovered_at TEXT NOT NULL,
    UNIQUE(game, code)
);

CREATE TABLE IF NOT EXISTS deliveries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    code_id INTEGER NOT NULL REFERENCES codes(id) ON DELETE CASCADE,
    webhook_id TEXT NOT NULL REFERENCES webhooks(id) ON DELETE CASCADE,
    status TEXT NOT NULL,
    attempted_at TEXT NOT NULL,
    error TEXT,
    UNIQUE(code_id, webhook_id, status)
);
```

- [ ] **Step 2: Write conftest.py with a per-test isolated DB fixture**

`tests/conftest.py`:
```python
import pytest
from app import db


@pytest.fixture
def db_path(tmp_path):
    path = str(tmp_path / "test.db")
    db.configure(path)
    db.init_db()
    yield path
```

- [ ] **Step 3: Write failing tests**

`tests/test_db.py`:
```python
import json
import pytest
from app import db


def test_init_db_creates_config_row_with_secret_key(db_path):
    config = db.get_config()
    assert config["check_interval"] == 300
    assert config["timezone"] == "UTC"
    assert config["telemetry_enabled"] == 0
    assert config["auth_token_hash"] is None
    assert len(config["flask_secret_key"]) >= 32


def test_update_config_persists_changes(db_path):
    db.update_config(check_interval=600, timezone="Asia/Tokyo")
    config = db.get_config()
    assert config["check_interval"] == 600
    assert config["timezone"] == "Asia/Tokyo"


def test_add_webhook_returns_uuid_and_persists(db_path):
    webhook_id = db.add_webhook("Main", "https://discord.com/api/webhooks/1/token", {"genshin": True})
    assert len(webhook_id) == 36  # uuid4 string
    webhooks = db.list_webhooks()
    assert len(webhooks) == 1
    assert webhooks[0]["id"] == webhook_id
    assert webhooks[0]["games"] == {"genshin": True}


def test_get_webhook_missing_returns_none(db_path):
    assert db.get_webhook("does-not-exist") is None


def test_update_webhook_changes_fields(db_path):
    webhook_id = db.add_webhook("Main", "https://discord.com/api/webhooks/1/token", {"genshin": True})
    ok = db.update_webhook(webhook_id, name="Renamed", games={"genshin": False, "starrail": True})
    assert ok is True
    updated = db.get_webhook(webhook_id)
    assert updated["name"] == "Renamed"
    assert updated["games"] == {"genshin": False, "starrail": True}


def test_update_webhook_missing_returns_false(db_path):
    assert db.update_webhook("nope", name="x") is False


def test_delete_webhook_removes_it(db_path):
    webhook_id = db.add_webhook("Main", "https://discord.com/api/webhooks/1/token", {"genshin": True})
    assert db.delete_webhook(webhook_id) is True
    assert db.list_webhooks() == []


def test_delete_webhook_missing_returns_false(db_path):
    assert db.delete_webhook("nope") is False
```

- [ ] **Step 4: Run tests to verify they fail**

Run: `pytest tests/test_db.py -v`
Expected: FAIL with `ModuleNotFoundError` / `AttributeError` (db.py doesn't exist yet).

- [ ] **Step 5: Implement `app/db.py` (core section)**

```python
"""SQLite data access layer. Module-configured path; call configure() before use."""
import json
import os
import secrets
import sqlite3
import uuid

_SCHEMA_PATH = os.path.join(os.path.dirname(__file__), "schema.sql")
_db_path = None


def configure(path: str) -> None:
    global _db_path
    _db_path = path


def get_connection() -> sqlite3.Connection:
    conn = sqlite3.connect(_db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_db() -> None:
    directory = os.path.dirname(_db_path)
    if directory:
        os.makedirs(directory, exist_ok=True)
    conn = get_connection()
    try:
        with open(_SCHEMA_PATH) as f:
            conn.executescript(f.read())
        conn.execute(
            "INSERT OR IGNORE INTO config (id, flask_secret_key) VALUES (1, ?)",
            (secrets.token_hex(32),),
        )
        conn.commit()
    finally:
        conn.close()


def get_config() -> dict:
    conn = get_connection()
    try:
        row = conn.execute("SELECT * FROM config WHERE id = 1").fetchone()
        return dict(row)
    finally:
        conn.close()


def update_config(**fields) -> None:
    if not fields:
        return
    allowed = {"check_interval", "timezone", "telemetry_enabled", "auth_token_hash"}
    updates = {k: v for k, v in fields.items() if k in allowed}
    if not updates:
        return
    set_clause = ", ".join(f"{k} = ?" for k in updates)
    conn = get_connection()
    try:
        conn.execute(f"UPDATE config SET {set_clause} WHERE id = 1", list(updates.values()))
        conn.commit()
    finally:
        conn.close()


def _webhook_row_to_dict(row) -> dict:
    return {
        "id": row["id"],
        "name": row["name"],
        "url": row["url"],
        "games": json.loads(row["games_json"]),
    }


def list_webhooks() -> list:
    conn = get_connection()
    try:
        rows = conn.execute("SELECT * FROM webhooks").fetchall()
        return [_webhook_row_to_dict(r) for r in rows]
    finally:
        conn.close()


def get_webhook(webhook_id: str):
    conn = get_connection()
    try:
        row = conn.execute("SELECT * FROM webhooks WHERE id = ?", (webhook_id,)).fetchone()
        return _webhook_row_to_dict(row) if row else None
    finally:
        conn.close()


def add_webhook(name: str, url: str, games: dict) -> str:
    webhook_id = str(uuid.uuid4())
    conn = get_connection()
    try:
        conn.execute(
            "INSERT INTO webhooks (id, name, url, games_json) VALUES (?, ?, ?, ?)",
            (webhook_id, name, url, json.dumps(games)),
        )
        conn.commit()
    finally:
        conn.close()
    return webhook_id


def update_webhook(webhook_id: str, **fields) -> bool:
    allowed = {"name", "url", "games"}
    updates = {k: v for k, v in fields.items() if k in allowed}
    if not updates:
        return get_webhook(webhook_id) is not None
    if "games" in updates:
        updates["games_json"] = json.dumps(updates.pop("games"))
    set_clause = ", ".join(f"{k} = ?" for k in updates)
    conn = get_connection()
    try:
        cursor = conn.execute(
            f"UPDATE webhooks SET {set_clause} WHERE id = ?", list(updates.values()) + [webhook_id]
        )
        conn.commit()
        return cursor.rowcount > 0
    finally:
        conn.close()


def delete_webhook(webhook_id: str) -> bool:
    conn = get_connection()
    try:
        cursor = conn.execute("DELETE FROM webhooks WHERE id = ?", (webhook_id,))
        conn.commit()
        return cursor.rowcount > 0
    finally:
        conn.close()
```

- [ ] **Step 6: Run tests to verify they pass**

Run: `pytest tests/test_db.py -v`
Expected: PASS (8 tests)

- [ ] **Step 7: Commit**

```bash
git add app/schema.sql app/db.py tests/conftest.py tests/test_db.py
git commit -m "feat: add SQLite schema and config/webhook DAO"
```

---

## Task 3: `db.py` codes/deliveries, migration, and cleanup

**Files:**
- Modify: `app/db.py`
- Test: `tests/test_db.py` (append)
- Test: `tests/test_migration.py`

**Interfaces:**
- Consumes: `games.normalize_code` (Task 1); `db.configure`, `db.init_db`, `db.add_webhook`, `db.list_webhooks` (Task 2)
- Produces:
  - `db.upsert_code(game: str, code: str, rewards: list, expiration: datetime | None) -> int` (returns `code_id`; normalizes via `games.normalize_code`)
  - `db.unsent_webhooks_for_code(code_id: int, game: str) -> list[dict]` (webhooks with `games[game] is True` and no `success` delivery row for this code)
  - `db.record_delivery(code_id: int, webhook_id: str, status: str, error: str | None = None) -> None`
  - `db.get_sent_codes_with_expiration() -> dict` — `{game: [{"code", "expiration", "expiration_status"}]}`
  - `db.get_local_statistics() -> dict` — `{"total_by_game": {...}, "last_7_days": int, "last_30_days": int, "frequency": [{"date": "YYYY-MM-DD", "count": int}, ...]}`
  - `db.prune_old_codes(now: datetime) -> int` (returns rows deleted)
  - `db.migrate_from_json(config_path: str, codes_path: str) -> dict | None` (returns migration summary dict, or `None` if nothing to migrate)

- [ ] **Step 1: Write failing tests for codes/deliveries**

Append to `tests/test_db.py`:
```python
from datetime import datetime, timedelta, timezone


def test_upsert_code_normalizes_and_dedupes(db_path):
    id1 = db.upsert_code("genshin", "  abc123 ", [], None)
    id2 = db.upsert_code("genshin", "ABC123", [], None)
    assert id1 == id2


def test_upsert_code_stores_expiration(db_path):
    exp = datetime.now(timezone.utc) + timedelta(days=1)
    code_id = db.upsert_code("genshin", "EXPCODE", [{"name": "Mora", "count": 100}], exp)
    conn = db.get_connection()
    row = conn.execute("SELECT * FROM codes WHERE id = ?", (code_id,)).fetchone()
    conn.close()
    assert row["expiration"] == exp.isoformat()
    assert "Mora" in row["rewards_json"]


def test_unsent_webhooks_for_code_filters_by_game_and_delivery(db_path):
    wh_genshin = db.add_webhook("W1", "https://discord.com/api/webhooks/1/t", {"genshin": True, "starrail": False})
    wh_starrail = db.add_webhook("W2", "https://discord.com/api/webhooks/2/t", {"genshin": False, "starrail": True})
    code_id = db.upsert_code("genshin", "CODE1", [], None)

    targets = db.unsent_webhooks_for_code(code_id, "genshin")
    assert [w["id"] for w in targets] == [wh_genshin]

    db.record_delivery(code_id, wh_genshin, "success")
    targets_after = db.unsent_webhooks_for_code(code_id, "genshin")
    assert targets_after == []


def test_unsent_webhooks_for_code_retries_after_failure(db_path):
    wh = db.add_webhook("W1", "https://discord.com/api/webhooks/1/t", {"genshin": True})
    code_id = db.upsert_code("genshin", "CODE1", [], None)
    db.record_delivery(code_id, wh, "failed", "timeout")
    targets = db.unsent_webhooks_for_code(code_id, "genshin")
    assert [w["id"] for w in targets] == [wh]


def test_get_local_statistics_counts_by_game(db_path):
    db.upsert_code("genshin", "A", [], None)
    db.upsert_code("genshin", "B", [], None)
    db.upsert_code("starrail", "C", [], None)
    stats = db.get_local_statistics()
    assert stats["total_by_game"]["genshin"] == 2
    assert stats["total_by_game"]["starrail"] == 1


def test_prune_old_codes_removes_expired_past_grace_period(db_path):
    old_exp = datetime.now(timezone.utc) - timedelta(days=31)
    recent_exp = datetime.now(timezone.utc) - timedelta(days=5)
    db.upsert_code("genshin", "OLD", [], old_exp)
    db.upsert_code("genshin", "RECENT", [], recent_exp)
    deleted = db.prune_old_codes(datetime.now(timezone.utc))
    assert deleted == 1
    conn = db.get_connection()
    remaining = [r["code"] for r in conn.execute("SELECT code FROM codes").fetchall()]
    conn.close()
    assert remaining == ["RECENT"]


def test_prune_old_codes_removes_undated_after_90_days(db_path, monkeypatch):
    code_id = db.upsert_code("genshin", "NODATE", [], None)
    conn = db.get_connection()
    old_discovered = (datetime.now(timezone.utc) - timedelta(days=91)).isoformat()
    conn.execute("UPDATE codes SET discovered_at = ? WHERE id = ?", (old_discovered, code_id))
    conn.commit()
    conn.close()
    deleted = db.prune_old_codes(datetime.now(timezone.utc))
    assert deleted == 1
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/test_db.py -v -k "upsert_code or unsent_webhooks or local_statistics or prune"`
Expected: FAIL with `AttributeError` (functions don't exist yet).

- [ ] **Step 3: Implement codes/deliveries/statistics/cleanup functions**

Append to `app/db.py` (add imports `from datetime import datetime, timedelta, timezone` and `from app import games` at the top):

```python
def upsert_code(game: str, code: str, rewards: list, expiration) -> int:
    normalized = games.normalize_code(code)
    now = datetime.now(timezone.utc).isoformat()
    exp_str = expiration.isoformat() if expiration else None
    conn = get_connection()
    try:
        conn.execute(
            """INSERT INTO codes (game, code, rewards_json, expiration, discovered_at)
               VALUES (?, ?, ?, ?, ?)
               ON CONFLICT(game, code) DO NOTHING""",
            (game, normalized, json.dumps(rewards), exp_str, now),
        )
        conn.commit()
        row = conn.execute(
            "SELECT id FROM codes WHERE game = ? AND code = ?", (game, normalized)
        ).fetchone()
        return row["id"]
    finally:
        conn.close()


def unsent_webhooks_for_code(code_id: int, game: str) -> list:
    conn = get_connection()
    try:
        rows = conn.execute("SELECT * FROM webhooks").fetchall()
        webhooks = [_webhook_row_to_dict(r) for r in rows]
        already_sent = {
            r["webhook_id"]
            for r in conn.execute(
                "SELECT webhook_id FROM deliveries WHERE code_id = ? AND status = 'success'",
                (code_id,),
            ).fetchall()
        }
    finally:
        conn.close()
    return [
        w for w in webhooks
        if w["games"].get(game) is True and w["id"] not in already_sent
    ]


def record_delivery(code_id: int, webhook_id: str, status: str, error=None) -> None:
    conn = get_connection()
    try:
        conn.execute(
            """INSERT INTO deliveries (code_id, webhook_id, status, attempted_at, error)
               VALUES (?, ?, ?, ?, ?)
               ON CONFLICT(code_id, webhook_id, status) DO UPDATE SET attempted_at = excluded.attempted_at, error = excluded.error""",
            (code_id, webhook_id, status, datetime.now(timezone.utc).isoformat(), error),
        )
        conn.commit()
    finally:
        conn.close()


def get_sent_codes_with_expiration() -> dict:
    conn = get_connection()
    try:
        rows = conn.execute(
            """SELECT c.game, c.code, c.expiration
               FROM codes c
               JOIN deliveries d ON d.code_id = c.id
               WHERE d.status = 'success'
               GROUP BY c.id
               ORDER BY c.discovered_at"""
        ).fetchall()
    finally:
        conn.close()
    result: dict = {}
    for row in rows:
        exp = None
        if row["expiration"]:
            exp = datetime.fromisoformat(row["expiration"])
        status = games.get_expiration_status(exp)
        result.setdefault(row["game"], []).append(
            {"code": row["code"], "expiration": row["expiration"], "expiration_status": status}
        )
    return result


def get_local_statistics() -> dict:
    conn = get_connection()
    try:
        totals = conn.execute("SELECT game, COUNT(*) as cnt FROM codes GROUP BY game").fetchall()
        now = datetime.now(timezone.utc)
        week_ago = (now - timedelta(days=7)).isoformat()
        month_ago = (now - timedelta(days=30)).isoformat()
        last_7 = conn.execute(
            "SELECT COUNT(*) as cnt FROM codes WHERE discovered_at >= ?", (week_ago,)
        ).fetchone()["cnt"]
        last_30 = conn.execute(
            "SELECT COUNT(*) as cnt FROM codes WHERE discovered_at >= ?", (month_ago,)
        ).fetchone()["cnt"]
        freq_rows = conn.execute(
            """SELECT substr(discovered_at, 1, 10) as day, COUNT(*) as cnt
               FROM codes WHERE discovered_at >= ?
               GROUP BY day ORDER BY day""",
            (month_ago,),
        ).fetchall()
    finally:
        conn.close()
    return {
        "total_by_game": {r["game"]: r["cnt"] for r in totals},
        "last_7_days": last_7,
        "last_30_days": last_30,
        "frequency": [{"date": r["day"], "count": r["cnt"]} for r in freq_rows],
    }


def prune_old_codes(now: datetime) -> int:
    expiry_cutoff = (now - timedelta(days=30)).isoformat()
    discovered_cutoff = (now - timedelta(days=90)).isoformat()
    conn = get_connection()
    try:
        cursor = conn.execute(
            """DELETE FROM codes
               WHERE (expiration IS NOT NULL AND expiration < ?)
                  OR (expiration IS NULL AND discovered_at < ?)""",
            (expiry_cutoff, discovered_cutoff),
        )
        conn.commit()
        return cursor.rowcount
    finally:
        conn.close()


def migrate_from_json(config_path: str, codes_path: str):
    if not os.path.exists(config_path) and not os.path.exists(codes_path):
        return None

    summary = {"webhooks": 0, "codes": 0, "backfilled_deliveries": 0}

    if os.path.exists(config_path):
        with open(config_path) as f:
            old_config = json.load(f)
        update_config(
            check_interval=old_config.get("check_interval", 300),
            timezone=old_config.get("timezone", "UTC"),
        )
        webhook_id_by_name_url = {}
        for wh in old_config.get("webhooks", []):
            new_id = add_webhook(wh.get("name", "Webhook"), wh.get("url", ""), wh.get("games", {}))
            webhook_id_by_name_url[wh.get("url", "")] = new_id
            summary["webhooks"] += 1
        os.rename(config_path, config_path + ".bak")

    if os.path.exists(codes_path):
        with open(codes_path) as f:
            old_data = json.load(f)
        if "codes" in old_data and "expiration" in old_data:
            old_codes, old_expiration = old_data["codes"], old_data["expiration"]
        else:
            old_codes, old_expiration = old_data, {}

        current_webhooks = list_webhooks()
        for game, code_list in old_codes.items():
            for raw_code in code_list:
                exp_str = old_expiration.get(game, {}).get(raw_code)
                exp = datetime.fromisoformat(exp_str) if exp_str else None
                code_id = upsert_code(game, raw_code, [], exp)
                summary["codes"] += 1
                for wh in current_webhooks:
                    if wh["games"].get(game) is True:
                        record_delivery(code_id, wh["id"], "success")
                        summary["backfilled_deliveries"] += 1
        os.rename(codes_path, codes_path + ".bak")

    return summary
```

- [ ] **Step 4: Write migration-specific integration test**

`tests/test_migration.py`:
```python
import json
from app import db


def test_migrate_from_json_backfills_deliveries_for_current_webhooks(tmp_path, monkeypatch):
    db_file = tmp_path / "app.db"
    db.configure(str(db_file))
    db.init_db()

    config_path = tmp_path / "config.json"
    codes_path = tmp_path / "sent_codes.json"

    config_path.write_text(json.dumps({
        "webhooks": [
            {"name": "Main", "url": "https://discord.com/api/webhooks/1/t", "games": {"genshin": True, "starrail": False}}
        ],
        "check_interval": 300,
        "timezone": "UTC",
    }))
    codes_path.write_text(json.dumps({
        "codes": {"genshin": ["OLDCODE"], "starrail": ["OTHERCODE"]},
        "expiration": {"genshin": {"OLDCODE": "2027-01-01T00:00:00+00:00"}},
    }))

    summary = db.migrate_from_json(str(config_path), str(codes_path))

    assert summary["webhooks"] == 1
    assert summary["codes"] == 2
    assert summary["backfilled_deliveries"] == 1  # only genshin webhook, only genshin code

    webhooks = db.list_webhooks()
    assert len(webhooks) == 1
    conn = db.get_connection()
    delivered = conn.execute("SELECT COUNT(*) as c FROM deliveries WHERE status='success'").fetchone()["c"]
    conn.close()
    assert delivered == 1

    assert (tmp_path / "config.json.bak").exists()
    assert (tmp_path / "sent_codes.json.bak").exists()
    assert not config_path.exists()


def test_migrate_from_json_returns_none_when_no_legacy_files(tmp_path):
    db_file = tmp_path / "app2.db"
    db.configure(str(db_file))
    db.init_db()
    result = db.migrate_from_json(str(tmp_path / "missing_config.json"), str(tmp_path / "missing_codes.json"))
    assert result is None
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `pytest tests/test_db.py tests/test_migration.py -v`
Expected: PASS (all tests, ~15 in test_db.py + 2 in test_migration.py)

- [ ] **Step 6: Commit**

```bash
git add app/db.py tests/test_db.py tests/test_migration.py
git commit -m "feat: add code/delivery tracking, local stats, cleanup, and JSON migration"
```

---

## Task 4: `discord.py`

**Files:**
- Create: `app/discord.py`
- Test: `tests/test_discord.py`

**Interfaces:**
- Consumes: `games.GAMES_DATA`, `games.get_expiration_status` (Task 1)
- Produces:
  - `discord_client.is_valid_discord_webhook_url(url: str) -> bool`
  - `discord_client.format_expiration_for_discord(expiration_date, tz_name: str) -> str`
  - `discord_client.build_code_embed(game_key: str, code: str, rewards: list, expiration_date, tz_name: str) -> dict`
  - `discord_client.send_code_notification(webhook: dict, game_key: str, code: str, rewards: list, expiration_date, tz_name: str) -> tuple[bool, str | None]`
  - `discord_client.send_raw_payload(url: str, payload: dict) -> tuple[bool, str | None]`
  - `discord_client.build_test_payload() -> dict`
  - `discord_client.build_support_payload() -> dict`

Module name is `app/discord.py` but imported as `from app import discord as discord_client` everywhere else in the plan, to avoid shadowing the third-party `discord.py` package name in reader's mental model and to avoid confusion with the stdlib-adjacent `requests` usage below (the file itself is just named `discord.py`; only the *import alias* used elsewhere is `discord_client`).

- [ ] **Step 1: Write failing tests**

`tests/test_discord.py`:
```python
from datetime import datetime, timedelta, timezone
from unittest.mock import patch, MagicMock

from app import discord as discord_client


def test_is_valid_discord_webhook_url_accepts_discord_com():
    assert discord_client.is_valid_discord_webhook_url(
        "https://discord.com/api/webhooks/123456/abcDEF"
    )


def test_is_valid_discord_webhook_url_accepts_discordapp_com():
    assert discord_client.is_valid_discord_webhook_url(
        "https://discordapp.com/api/webhooks/123456/abcDEF"
    )


def test_is_valid_discord_webhook_url_rejects_other_hosts():
    assert not discord_client.is_valid_discord_webhook_url("https://evil.example.com/steal")
    assert not discord_client.is_valid_discord_webhook_url("http://discord.com/api/webhooks/1/t")
    assert not discord_client.is_valid_discord_webhook_url("")
    assert not discord_client.is_valid_discord_webhook_url(None)


def test_build_code_embed_includes_code_and_redeem_link():
    embed = discord_client.build_code_embed("genshin", "ABC123", [], None, "UTC")
    assert "ABC123" in embed["description"]
    assert "genshin.hoyoverse.com" in embed["description"]
    assert embed["color"] == 0x00BFFF


def test_build_code_embed_includes_rewards():
    embed = discord_client.build_code_embed(
        "genshin", "ABC123", [{"name": "Primogems", "count": 60}], None, "UTC"
    )
    assert "Primogems x60" in embed["description"]


def test_format_expiration_for_discord_critical_within_48h():
    soon = datetime.now(timezone.utc) + timedelta(hours=5)
    text = discord_client.format_expiration_for_discord(soon, "UTC")
    assert "EXPIRING SOON" in text


def test_format_expiration_for_discord_none_returns_empty_string():
    assert discord_client.format_expiration_for_discord(None, "UTC") == ""


def test_send_code_notification_success():
    fake_response = MagicMock(status_code=204)
    webhook = {"id": "w1", "url": "https://discord.com/api/webhooks/1/t", "name": "Main"}
    with patch("app.discord.requests.post", return_value=fake_response) as mock_post:
        ok, error = discord_client.send_code_notification(webhook, "genshin", "ABC123", [], None, "UTC")
    assert ok is True
    assert error is None
    mock_post.assert_called_once()


def test_send_code_notification_rejects_non_discord_url():
    webhook = {"id": "w1", "url": "https://evil.example.com/steal", "name": "Main"}
    ok, error = discord_client.send_code_notification(webhook, "genshin", "ABC123", [], None, "UTC")
    assert ok is False
    assert "Invalid" in error


def test_send_code_notification_reports_http_error():
    fake_response = MagicMock(status_code=404)
    webhook = {"id": "w1", "url": "https://discord.com/api/webhooks/1/t", "name": "Main"}
    with patch("app.discord.requests.post", return_value=fake_response):
        ok, error = discord_client.send_code_notification(webhook, "genshin", "ABC123", [], None, "UTC")
    assert ok is False
    assert "404" in error


def test_send_code_notification_reports_exception():
    webhook = {"id": "w1", "url": "https://discord.com/api/webhooks/1/t", "name": "Main"}
    with patch("app.discord.requests.post", side_effect=ConnectionError("timeout")):
        ok, error = discord_client.send_code_notification(webhook, "genshin", "ABC123", [], None, "UTC")
    assert ok is False
    assert "timeout" in error


def test_send_raw_payload_rejects_non_discord_url():
    ok, error = discord_client.send_raw_payload("https://evil.example.com/steal", {})
    assert ok is False
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/test_discord.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'app.discord'`

- [ ] **Step 3: Implement `app/discord.py`**

```python
"""Discord embed building and webhook delivery, with SSRF-safe URL validation."""
import re
import time
from datetime import datetime, timezone

import requests

from app import games

_DISCORD_WEBHOOK_RE = re.compile(r"^https://(discord|discordapp)\.com/api/webhooks/")

_MASCOTS = {
    "genshin": {
        "name": "Paimon",
        "avatar": "https://fastcdn.hoyoverse.com/static-resource-v2/2023/11/08/9db76fb146f82c045bc276956f86e047_6878380451593228482.png",
    },
    "starrail": {
        "name": "PomPom",
        "avatar": "https://fastcdn.hoyoverse.com/static-resource-v2/2025/09/24/de09aa694c26b87448cf03af683e3109_6737621355140099473.jpg",
    },
    "zenless": {
        "name": "Eous",
        "avatar": "https://hyl-static-res-prod.hoyolab.com/communityweb/business/nap.png",
    },
}

_COLORS = {"genshin": 0x00BFFF, "starrail": 0x9B59B6, "zenless": 0xF1C40F}


def is_valid_discord_webhook_url(url) -> bool:
    return bool(url) and bool(_DISCORD_WEBHOOK_RE.match(url))


def format_expiration_for_discord(expiration_date, tz_name: str) -> str:
    if not expiration_date:
        return ""
    status = games.get_expiration_status(expiration_date)
    try:
        from zoneinfo import ZoneInfo
        local = expiration_date.astimezone(ZoneInfo(tz_name))
    except Exception:
        local = expiration_date
    formatted_time = local.strftime("%b %d, %Y at %H:%M")
    tz_abbr = local.strftime("%Z")

    if status["urgency"] == "critical":
        return f"\n\n\U0001F534 **EXPIRING SOON!**\n⏰ Expires: **{formatted_time} {tz_abbr}** ({status['text']})"
    elif status["urgency"] == "expired":
        return "\n\n⚫ **EXPIRED**"
    else:
        emoji = {"soon": "\U0001F7E0", "normal": "\U0001F7E2"}.get(status["urgency"], "\U0001F7E2")
        return f"\n\n{emoji} ⏰ Expires: **{formatted_time} {tz_abbr}**"


def build_code_embed(game_key: str, code: str, rewards: list, expiration_date, tz_name: str) -> dict:
    game_data = games.GAMES_DATA.get(game_key, {})
    game_name = game_data.get("name", game_key)
    redeem_url = game_data.get("redeem_url", "")

    reward_str = ""
    if rewards:
        items = [
            f"{r.get('name', 'Unknown')} x{r.get('count', 1)}" if isinstance(r, dict) else str(r)
            for r in rewards
        ]
        reward_str = "\n**Rewards:** " + ", ".join(items)

    expiration_text = format_expiration_for_discord(expiration_date, tz_name)

    return {
        "title": f"\U0001F381 New Code Available for {game_name}!",
        "description": f"**Code:** `{code}`{reward_str}\n\n**Redeem Link:**\n{redeem_url}{code}{expiration_text}",
        "color": _COLORS.get(game_key, 0x7289DA),
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "footer": {"text": "HoYoLab Code Notifier"},
    }


def send_raw_payload(url: str, payload: dict):
    if not is_valid_discord_webhook_url(url):
        return False, "Invalid webhook URL"
    try:
        response = requests.post(url, json=payload, timeout=10)
        if response.status_code in (200, 204):
            return True, None
        return False, f"HTTP {response.status_code}"
    except Exception as e:
        return False, str(e)


def send_code_notification(webhook: dict, game_key: str, code: str, rewards: list, expiration_date, tz_name: str):
    if not is_valid_discord_webhook_url(webhook.get("url")):
        return False, "Invalid webhook URL"
    mascot = _MASCOTS.get(game_key, {"name": "HoYoLab", "avatar": ""})
    embed = build_code_embed(game_key, code, rewards, expiration_date, tz_name)
    payload = {"username": mascot["name"], "avatar_url": mascot["avatar"], "embeds": [embed]}
    return send_raw_payload(webhook["url"], payload)


def build_test_payload() -> dict:
    return {
        "username": "Paimon",
        "avatar_url": _MASCOTS["genshin"]["avatar"],
        "embeds": [{
            "title": "\U0001F514 Test Notification",
            "description": "HoYoLab Code Notifier is configured correctly!",
            "color": 0x2ECC71,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }],
    }


def build_support_payload() -> dict:
    return {
        "username": "HoYoLab Code Notifier",
        "avatar_url": _MASCOTS["genshin"]["avatar"],
        "embeds": [{
            "title": "\U0001F49D Support HoYoLab Code Notifier",
            "description": (
                "Hey Travelers! \U0001F44B\n\n"
                "Enjoying automatic code notifications? This project is **free & open source**, "
                "crafted with love by **TheInfamousToTo**!\n\n"
                "If it's saved you from missing codes, consider giving back:"
            ),
            "color": 0x7C83FF,
            "fields": [
                {"name": "⭐ Star the Project", "value": "[GitHub Repository](https://github.com/TheInfamousToTo/hoyolab-code-notifier)", "inline": True},
                {"name": "\U0001F496 Sponsor", "value": "[GitHub Sponsors](https://github.com/sponsors/TheInfamousToTo)", "inline": True},
                {"name": "☕ Buy Me a Coffee", "value": "[buymeacoffee.com](https://www.buymeacoffee.com/theinfamoustoto)", "inline": True},
                {"name": "❤️ Ko-fi", "value": "[ko-fi.com](https://ko-fi.com/theinfamoustoto)", "inline": True},
                {"name": "\U0001F4B3 PayPal", "value": "[paypal.me](https://paypal.me/alsatrawi)", "inline": True},
                {"name": "\U0001F3AE In-Game Support", "value": "Genshin UID: `707631903`\n*(Genesis Crystals welcome!)*", "inline": True},
            ],
            "thumbnail": {"url": _MASCOTS["genshin"]["avatar"]},
            "footer": {"text": "Every bit helps keep this project alive! Thank you! \U0001F64F"},
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }],
    }
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest tests/test_discord.py -v`
Expected: PASS (11 tests)

- [ ] **Step 5: Commit**

```bash
git add app/discord.py tests/test_discord.py
git commit -m "feat: add discord.py with SSRF-safe webhook delivery"
```

---

## Task 5: `auth.py`

**Files:**
- Create: `app/auth.py`
- Test: `tests/test_auth.py`

**Interfaces:**
- Consumes: `db.get_config`, `db.update_config` (Task 2)
- Produces:
  - `auth.hash_token(token: str) -> str`
  - `auth.verify_token(token: str, stored_hash: str) -> bool`
  - `auth.is_auth_configured() -> bool`
  - `auth.mask_url(url: str) -> str`
  - `auth.init_app(app: Flask) -> None` — sets `app.secret_key` from `db.get_config()["flask_secret_key"]`, registers a `before_request` guard
  - `auth.login(token: str) -> bool` — verifies token, sets `flask.session["authenticated"] = True` on success

- [ ] **Step 1: Write failing tests**

`tests/test_auth.py`:
```python
import pytest
from flask import Flask
from app import auth, db


def test_hash_token_is_deterministic_sha256():
    h1 = auth.hash_token("mysecret")
    h2 = auth.hash_token("mysecret")
    assert h1 == h2
    assert len(h1) == 64  # sha256 hex digest


def test_verify_token_matches_correct_token():
    stored = auth.hash_token("mysecret")
    assert auth.verify_token("mysecret", stored) is True


def test_verify_token_rejects_wrong_token():
    stored = auth.hash_token("mysecret")
    assert auth.verify_token("wrong", stored) is False


def test_mask_url_hides_middle_of_webhook_url():
    masked = auth.mask_url("https://discord.com/api/webhooks/123456789/AbCdEfGhIjKlMnOp")
    assert masked.startswith("https://discord.com/api/webhooks/123456789/")
    assert "AbCdEfGhIjKlMnOp" not in masked
    assert masked.endswith("...")


def test_is_auth_configured_false_when_no_hash(db_path):
    assert auth.is_auth_configured() is False


def test_is_auth_configured_true_when_hash_set(db_path):
    db.update_config(auth_token_hash=auth.hash_token("secret"))
    assert auth.is_auth_configured() is True


def _make_app(db_path):
    app = Flask(__name__)
    auth.init_app(app)
    @app.route("/api/protected")
    def protected():
        return "ok"
    @app.route("/api/auth/login", methods=["POST"])
    def login_route():
        from flask import request, session
        if auth.login(request.json.get("token", "")):
            return {"success": True}
        return {"success": False}, 401
    return app


def test_no_requests_blocked_when_auth_not_configured(db_path):
    app = _make_app(db_path)
    client = app.test_client()
    resp = client.get("/api/protected")
    assert resp.status_code == 200


def test_requests_blocked_when_auth_configured_and_no_session(db_path):
    db.update_config(auth_token_hash=auth.hash_token("secret"))
    app = _make_app(db_path)
    client = app.test_client()
    resp = client.get("/api/protected")
    assert resp.status_code == 401


def test_bearer_header_grants_access(db_path):
    db.update_config(auth_token_hash=auth.hash_token("secret"))
    app = _make_app(db_path)
    client = app.test_client()
    resp = client.get("/api/protected", headers={"Authorization": "Bearer secret"})
    assert resp.status_code == 200


def test_login_then_session_cookie_grants_access(db_path):
    db.update_config(auth_token_hash=auth.hash_token("secret"))
    app = _make_app(db_path)
    client = app.test_client()
    login_resp = client.post("/api/auth/login", json={"token": "secret"})
    assert login_resp.status_code == 200
    resp = client.get("/api/protected")
    assert resp.status_code == 200
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/test_auth.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'app.auth'`

- [ ] **Step 3: Implement `app/auth.py`**

```python
"""Optional shared-token auth. If no token is configured, all requests pass through."""
import hashlib
import hmac

from flask import request, session

from app import db


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def verify_token(token: str, stored_hash: str) -> bool:
    if not token or not stored_hash:
        return False
    return hmac.compare_digest(hash_token(token), stored_hash)


def is_auth_configured() -> bool:
    return bool(db.get_config().get("auth_token_hash"))


def mask_url(url: str) -> str:
    if not url:
        return url
    parts = url.rstrip("/").split("/")
    if len(parts) < 2:
        return url
    token_part = parts[-1]
    masked_token = (token_part[:3] + "..." + token_part[-3:]) if len(token_part) > 8 else "..."
    parts[-1] = masked_token
    return "/".join(parts)


def login(token: str) -> bool:
    config = db.get_config()
    stored_hash = config.get("auth_token_hash")
    if not stored_hash or not verify_token(token, stored_hash):
        return False
    session["authenticated"] = True
    session.permanent = True
    return True


def init_app(app) -> None:
    config = db.get_config()
    app.secret_key = config["flask_secret_key"]
    from datetime import timedelta
    app.permanent_session_lifetime = timedelta(days=30)

    @app.before_request
    def _guard():
        if not request.path.startswith("/api/"):
            return None
        if request.path == "/api/auth/login":
            return None
        if not is_auth_configured():
            return None
        if session.get("authenticated"):
            return None
        auth_header = request.headers.get("Authorization", "")
        if auth_header.startswith("Bearer "):
            token = auth_header[len("Bearer "):]
            stored_hash = db.get_config().get("auth_token_hash")
            if verify_token(token, stored_hash):
                return None
        return {"success": False, "message": "Authentication required"}, 401
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest tests/test_auth.py -v`
Expected: PASS (10 tests)

- [ ] **Step 5: Commit**

```bash
git add app/auth.py tests/test_auth.py
git commit -m "feat: add optional shared-token auth with URL masking"
```

---

## Task 6: `scheduler.py`

**Files:**
- Create: `app/scheduler.py`
- Modify: `requirements.txt` (add `apscheduler`, remove `pytz`)
- Test: `tests/test_scheduler.py`

**Interfaces:**
- Consumes: `games.GAMES_DATA`, `games.fetch_codes`, `games.parse_expiration_date`, `games.normalize_code` (Task 1); `db.upsert_code`, `db.unsent_webhooks_for_code`, `db.record_delivery`, `db.prune_old_codes`, `db.get_config` (Tasks 2-3); `discord_client.send_code_notification` (Task 4)
- Produces:
  - `scheduler_module.check_and_notify() -> None`
  - `scheduler_module.run_cleanup() -> None`
  - `scheduler_module.is_check_running() -> bool`
  - `scheduler_module.start(app, start_interval_job=True) -> BackgroundScheduler`
  - `scheduler_module.trigger_check_now() -> bool` (returns `False` if a check is already running)
  - `scheduler_module.reschedule_interval(seconds: int) -> None`
  - `scheduler_module.shutdown() -> None`

- [ ] **Step 1: Add apscheduler dependency**

`requirements.txt` — remove the `pytz==2024.2` line, add:
```
APScheduler==3.11.0
```

Run: `pip install -r requirements.txt -r requirements-dev.txt`

- [ ] **Step 2: Write failing tests**

`tests/test_scheduler.py`:
```python
import threading
import time
from unittest.mock import patch, MagicMock

from app import scheduler as scheduler_module, db


def test_check_and_notify_upserts_codes_and_sends_to_matching_webhooks(db_path):
    db.add_webhook("Main", "https://discord.com/api/webhooks/1/t", {"genshin": True})
    fake_codes = [{"code": "NEWCODE", "rewards": []}]

    with patch("app.scheduler.games.fetch_codes", side_effect=lambda g: fake_codes if g == "genshin" else []), \
         patch("app.scheduler.discord_client.send_code_notification", return_value=(True, None)) as mock_send:
        scheduler_module.check_and_notify()

    mock_send.assert_called_once()
    conn = db.get_connection()
    delivered = conn.execute("SELECT COUNT(*) as c FROM deliveries WHERE status='success'").fetchone()["c"]
    conn.close()
    assert delivered == 1


def test_check_and_notify_does_not_resend_already_delivered_codes(db_path):
    webhook_id = db.add_webhook("Main", "https://discord.com/api/webhooks/1/t", {"genshin": True})
    code_id = db.upsert_code("genshin", "OLDCODE", [], None)
    db.record_delivery(code_id, webhook_id, "success")

    with patch("app.scheduler.games.fetch_codes", side_effect=lambda g: [{"code": "OLDCODE"}] if g == "genshin" else []), \
         patch("app.scheduler.discord_client.send_code_notification") as mock_send:
        scheduler_module.check_and_notify()

    mock_send.assert_not_called()


def test_check_and_notify_skips_games_with_no_enabled_webhooks(db_path):
    with patch("app.scheduler.games.fetch_codes") as mock_fetch:
        scheduler_module.check_and_notify()
    mock_fetch.assert_not_called()


def test_run_cleanup_calls_db_prune(db_path):
    with patch("app.scheduler.db.prune_old_codes", return_value=3) as mock_prune:
        scheduler_module.run_cleanup()
    mock_prune.assert_called_once()


def test_is_check_running_reflects_lock_state(db_path):
    assert scheduler_module.is_check_running() is False


def test_trigger_check_now_returns_false_while_running(db_path):
    scheduler_module._check_running = True
    try:
        assert scheduler_module.trigger_check_now() is False
    finally:
        scheduler_module._check_running = False
```

- [ ] **Step 3: Run tests to verify they fail**

Run: `pytest tests/test_scheduler.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'app.scheduler'`

- [ ] **Step 4: Implement `app/scheduler.py`**

```python
"""APScheduler wiring: periodic code checks, manual trigger, and cleanup job."""
import threading
import time
from datetime import datetime, timezone

from apscheduler.schedulers.background import BackgroundScheduler

from app import db, games
from app import discord as discord_client

_scheduler = None
_check_lock = threading.Lock()
_check_running = False


def is_check_running() -> bool:
    return _check_running


def check_and_notify() -> None:
    global _check_running
    webhooks_by_game_needed = set()
    for wh in db.list_webhooks():
        for game, enabled in wh["games"].items():
            if enabled:
                webhooks_by_game_needed.add(game)

    for game_key in games.GAMES_DATA:
        if game_key not in webhooks_by_game_needed:
            continue
        for code_data in games.fetch_codes(game_key):
            raw_code = code_data.get("code", "")
            if not raw_code:
                continue
            expiration = games.parse_expiration_date(code_data)
            rewards = code_data.get("rewards", [])
            code_id = db.upsert_code(game_key, raw_code, rewards, expiration)
            targets = db.unsent_webhooks_for_code(code_id, game_key)
            normalized_code = games.normalize_code(raw_code)
            for webhook in targets:
                ok, error = discord_client.send_code_notification(
                    webhook, game_key, normalized_code, rewards, expiration,
                    db.get_config().get("timezone", "UTC"),
                )
                db.record_delivery(code_id, webhook["id"], "success" if ok else "failed", error)
                if ok:
                    time.sleep(1)


def run_cleanup() -> None:
    deleted = db.prune_old_codes(datetime.now(timezone.utc))
    print(f"Cleanup: pruned {deleted} old code(s)")


def _guarded_check() -> None:
    global _check_running
    with _check_lock:
        if _check_running:
            return
        _check_running = True
    try:
        check_and_notify()
    except Exception as e:
        print(f"Error in scheduled check: {e}")
    finally:
        with _check_lock:
            _check_running = False


def start(app, start_interval_job: bool = True):
    global _scheduler
    _scheduler = BackgroundScheduler()
    if start_interval_job:
        interval = db.get_config().get("check_interval", 300)
        _scheduler.add_job(_guarded_check, "interval", seconds=interval, id="check_and_notify", max_instances=1)
        _scheduler.add_job(run_cleanup, "cron", hour=3, id="cleanup", max_instances=1)
    _scheduler.start()
    return _scheduler


def trigger_check_now() -> bool:
    if _check_running:
        return False
    threading.Thread(target=_guarded_check, daemon=True).start()
    return True


def reschedule_interval(seconds: int) -> None:
    if _scheduler and _scheduler.get_job("check_and_notify"):
        _scheduler.reschedule_job("check_and_notify", trigger="interval", seconds=seconds)


def shutdown() -> None:
    global _scheduler
    if _scheduler:
        _scheduler.shutdown(wait=False)
        _scheduler = None
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `pytest tests/test_scheduler.py -v`
Expected: PASS (6 tests)

- [ ] **Step 6: Commit**

```bash
git add app/scheduler.py requirements.txt tests/test_scheduler.py
git commit -m "feat: add APScheduler-based checker with overlap protection"
```

---

## Task 7: Flask app factory and routes

**Files:**
- Modify: `app/__init__.py`
- Modify: `tests/conftest.py`
- Test: `tests/test_api.py`

**Interfaces:**
- Consumes: everything from Tasks 1-6 (`games`, `db`, `discord_client`, `auth`, `scheduler_module`)
- Produces: `create_app(db_path: str | None = None, start_scheduler: bool = True) -> Flask`; module-level `app = create_app()` for `gunicorn app:app`

- [ ] **Step 1: Extend conftest.py with an app/client fixture**

Replace `tests/conftest.py` entirely:
```python
import pytest
from app import db


@pytest.fixture
def db_path(tmp_path):
    path = str(tmp_path / "test.db")
    db.configure(path)
    db.init_db()
    yield path


@pytest.fixture
def app(tmp_path):
    from app import create_app
    application = create_app(db_path=str(tmp_path / "app.db"), start_scheduler=False)
    application.config["TESTING"] = True
    yield application


@pytest.fixture
def client(app):
    return app.test_client()
```

- [ ] **Step 2: Write failing API tests**

`tests/test_api.py`:
```python
from unittest.mock import patch


def test_index_serves_html(client):
    resp = client.get("/")
    assert resp.status_code == 200


def test_get_config_returns_defaults(client):
    resp = client.get("/api/config")
    assert resp.status_code == 200
    data = resp.get_json()
    assert data["check_interval"] == 300
    assert data["timezone"] == "UTC"
    assert "games_info" in data


def test_update_config_persists_check_interval(client):
    resp = client.post("/api/config", json={"check_interval": 900})
    assert resp.status_code == 200
    resp2 = client.get("/api/config")
    assert resp2.get_json()["check_interval"] == 900


def test_update_config_rejects_interval_below_60(client):
    client.post("/api/config", json={"check_interval": 10})
    resp = client.get("/api/config")
    assert resp.get_json()["check_interval"] == 60


def test_add_webhook_then_list_returns_masked_url(client):
    resp = client.post("/api/webhooks", json={
        "name": "Main", "url": "https://discord.com/api/webhooks/123456789/AbCdEfGhIjKlMnOp",
        "games": {"genshin": True},
    })
    assert resp.status_code == 200
    listed = client.get("/api/webhooks").get_json()["webhooks"]
    assert len(listed) == 1
    assert "AbCdEfGhIjKlMnOp" not in listed[0]["url"]


def test_add_webhook_rejects_duplicate_url(client):
    payload = {"name": "Main", "url": "https://discord.com/api/webhooks/1/t", "games": {"genshin": True}}
    client.post("/api/webhooks", json=payload)
    resp = client.post("/api/webhooks", json=payload)
    assert resp.status_code == 400


def test_update_webhook_by_uuid(client):
    add_resp = client.post("/api/webhooks", json={
        "name": "Main", "url": "https://discord.com/api/webhooks/1/t", "games": {"genshin": True},
    })
    webhook_id = add_resp.get_json()["id"]
    resp = client.put(f"/api/webhooks/{webhook_id}", json={"name": "Renamed"})
    assert resp.status_code == 200


def test_update_webhook_missing_id_returns_404(client):
    resp = client.put("/api/webhooks/does-not-exist", json={"name": "x"})
    assert resp.status_code == 404


def test_delete_webhook_by_uuid(client):
    add_resp = client.post("/api/webhooks", json={
        "name": "Main", "url": "https://discord.com/api/webhooks/1/t", "games": {"genshin": True},
    })
    webhook_id = add_resp.get_json()["id"]
    resp = client.delete(f"/api/webhooks/{webhook_id}")
    assert resp.status_code == 200
    assert client.get("/api/webhooks").get_json()["webhooks"] == []


def test_test_webhook_endpoint_rejects_non_discord_url(client):
    resp = client.post("/api/test-webhook", json={"webhook_url": "https://evil.example.com/steal"})
    data = resp.get_json()
    assert data["success"] is False


def test_test_webhook_endpoint_sends_to_valid_url(client):
    with patch("app.discord.requests.post") as mock_post:
        mock_post.return_value.status_code = 204
        resp = client.post("/api/test-webhook", json={"webhook_url": "https://discord.com/api/webhooks/1/t"})
    assert resp.get_json()["success"] is True


def test_check_now_triggers_and_returns_success(client):
    with patch("app.scheduler.trigger_check_now", return_value=True):
        resp = client.post("/api/check-now")
    assert resp.get_json()["success"] is True


def test_check_now_returns_false_when_already_running(client):
    with patch("app.scheduler.trigger_check_now", return_value=False):
        resp = client.post("/api/check-now")
    data = resp.get_json()
    assert data["success"] is False


def test_status_endpoint_returns_codes_with_expiration(client):
    resp = client.get("/api/status")
    assert resp.status_code == 200
    data = resp.get_json()
    assert "codes_with_expiration" in data


def test_status_endpoint_returns_sent_codes_for_stat_tiles(client):
    from app import db as db_module
    webhook_id = db_module.add_webhook("Main", "https://discord.com/api/webhooks/1/t", {"genshin": True})
    code_id = db_module.upsert_code("genshin", "STATCODE", [], None)
    db_module.record_delivery(code_id, webhook_id, "success")
    resp = client.get("/api/status")
    data = resp.get_json()
    assert data["sent_codes"]["genshin"] == ["STATCODE"]


def test_clear_codes_removes_all(client):
    resp = client.post("/api/clear-codes", json={})
    assert resp.status_code == 200


def test_auth_required_once_token_configured(client, app):
    from app import auth
    with app.app_context():
        from app import db as db_module
        db_module.update_config(auth_token_hash=auth.hash_token("secret"))
    resp = client.get("/api/config")
    assert resp.status_code == 401


def test_login_grants_access_after_token_configured(client, app):
    from app import auth
    with app.app_context():
        from app import db as db_module
        db_module.update_config(auth_token_hash=auth.hash_token("secret"))
    login_resp = client.post("/api/auth/login", json={"token": "secret"})
    assert login_resp.status_code == 200
    resp = client.get("/api/config")
    assert resp.status_code == 200
```

- [ ] **Step 3: Run tests to verify they fail**

Run: `pytest tests/test_api.py -v`
Expected: FAIL — `create_app` doesn't exist yet in `app/__init__.py`.

- [ ] **Step 4: Implement the app factory and routes**

Replace `app/__init__.py` entirely:
```python
"""Flask application factory."""
import os

from flask import Flask, render_template, request, jsonify, session

from app import db, auth, games
from app import discord as discord_client
from app import scheduler as scheduler_module


def create_app(db_path: str | None = None, start_scheduler: bool = True) -> Flask:
    flask_app = Flask(__name__)

    resolved_db_path = db_path or os.environ.get("DB_PATH", "/app/data/app.db")
    fresh_db = not os.path.exists(resolved_db_path)
    db.configure(resolved_db_path)
    db.init_db()

    if fresh_db:
        legacy_config_path = os.environ.get("CONFIG_PATH", "/app/data/config.json")
        legacy_codes_path = os.environ.get("CODES_PATH", "/app/data/sent_codes.json")
        summary = db.migrate_from_json(legacy_config_path, legacy_codes_path)
        if summary:
            print(f"Migrated legacy data: {summary}")

    auth.init_app(flask_app)

    if not auth.is_auth_configured():
        print("WARNING: No AUTH_TOKEN configured. The web UI and API are unauthenticated. "
              "Restrict network access or set a token in Settings.")

    env_token = os.environ.get("AUTH_TOKEN")
    if env_token:
        db.update_config(auth_token_hash=auth.hash_token(env_token))

    _register_routes(flask_app)

    if start_scheduler:
        scheduler_module.start(flask_app)

    return flask_app


def _register_routes(flask_app: Flask) -> None:

    @flask_app.route("/")
    def index():
        return render_template("index.html")

    @flask_app.route("/api/auth/status", methods=["GET"])
    def auth_status():
        return jsonify({
            "auth_configured": auth.is_auth_configured(),
            "authenticated": session.get("authenticated", False) or not auth.is_auth_configured(),
        })

    @flask_app.route("/api/auth/login", methods=["POST"])
    def auth_login():
        data = request.json or {}
        if auth.login(data.get("token", "")):
            return jsonify({"success": True})
        return jsonify({"success": False, "message": "Invalid token"}), 401

    @flask_app.route("/api/config", methods=["GET"])
    def get_config():
        config = db.get_config()
        games_info = {k: {"name": v["name"]} for k, v in games.GAMES_DATA.items()}
        return jsonify({
            "check_interval": config["check_interval"],
            "timezone": config["timezone"],
            "telemetry_enabled": bool(config["telemetry_enabled"]),
            "games_info": games_info,
        })

    @flask_app.route("/api/config", methods=["POST"])
    def update_config():
        data = request.json or {}
        updates = {}
        if "check_interval" in data:
            updates["check_interval"] = max(60, int(data["check_interval"]))
        if "timezone" in data:
            try:
                from zoneinfo import ZoneInfo
                ZoneInfo(data["timezone"])
                updates["timezone"] = data["timezone"]
            except Exception:
                pass
        if "telemetry_enabled" in data:
            updates["telemetry_enabled"] = 1 if data["telemetry_enabled"] else 0
        db.update_config(**updates)
        if "check_interval" in updates:
            scheduler_module.reschedule_interval(updates["check_interval"])
        return jsonify({"success": True, "message": "Configuration saved"})

    @flask_app.route("/api/status", methods=["GET"])
    def get_status():
        codes_with_expiration = db.get_sent_codes_with_expiration()
        sent_codes = {
            game: [c["code"] for c in code_list]
            for game, code_list in codes_with_expiration.items()
        }
        return jsonify({
            "codes_with_expiration": codes_with_expiration,
            "sent_codes": sent_codes,
            "checker_running": scheduler_module.is_check_running(),
        })

    @flask_app.route("/api/statistics", methods=["GET"])
    def get_statistics():
        return jsonify(db.get_local_statistics())

    @flask_app.route("/api/check-now", methods=["POST"])
    def check_now():
        started = scheduler_module.trigger_check_now()
        if started:
            return jsonify({"success": True, "message": "Check triggered"})
        return jsonify({"success": False, "message": "Check already in progress"})

    @flask_app.route("/api/webhooks", methods=["GET"])
    def list_webhooks():
        webhooks = db.list_webhooks()
        for wh in webhooks:
            wh["url"] = auth.mask_url(wh["url"])
        return jsonify({"webhooks": webhooks})

    @flask_app.route("/api/webhooks", methods=["POST"])
    def add_webhook():
        data = request.json or {}
        url = (data.get("url") or "").strip()
        name = (data.get("name") or "Webhook").strip()
        games_cfg = data.get("games", {"genshin": True, "starrail": True, "zenless": True})
        if not url:
            return jsonify({"success": False, "message": "Webhook URL is required"}), 400
        for existing in db.list_webhooks():
            if existing["url"] == url:
                return jsonify({"success": False, "message": "Webhook already exists"}), 400
        webhook_id = db.add_webhook(name, url, games_cfg)
        return jsonify({"success": True, "id": webhook_id, "message": "Webhook added"})

    @flask_app.route("/api/webhooks/<webhook_id>", methods=["PUT"])
    def update_webhook(webhook_id):
        if db.get_webhook(webhook_id) is None:
            return jsonify({"success": False, "message": "Webhook not found"}), 404
        data = request.json or {}
        fields = {}
        if "name" in data:
            fields["name"] = data["name"].strip()
        if "url" in data:
            fields["url"] = data["url"].strip()
        if "games" in data:
            fields["games"] = data["games"]
        db.update_webhook(webhook_id, **fields)
        return jsonify({"success": True, "message": "Webhook updated"})

    @flask_app.route("/api/webhooks/<webhook_id>", methods=["DELETE"])
    def remove_webhook(webhook_id):
        if not db.delete_webhook(webhook_id):
            return jsonify({"success": False, "message": "Webhook not found"}), 404
        return jsonify({"success": True, "message": "Webhook removed"})

    @flask_app.route("/api/webhooks/<webhook_id>/test", methods=["POST"])
    def test_specific_webhook(webhook_id):
        webhook = db.get_webhook(webhook_id)
        if not webhook:
            return jsonify({"success": False, "message": "Webhook not found"}), 404
        ok, error = discord_client.send_raw_payload(webhook["url"], discord_client.build_test_payload())
        if ok:
            return jsonify({"success": True, "message": "Test notification sent"})
        return jsonify({"success": False, "message": error})

    @flask_app.route("/api/test-webhook", methods=["POST"])
    def test_webhook():
        data = request.json or {}
        url = data.get("webhook_url")
        if not url:
            return jsonify({"success": False, "message": "No webhook URL configured"})
        ok, error = discord_client.send_raw_payload(url, discord_client.build_test_payload())
        if ok:
            return jsonify({"success": True, "message": "Test notification sent"})
        return jsonify({"success": False, "message": error})

    @flask_app.route("/api/webhooks/<webhook_id>/support", methods=["POST"])
    def send_support_to_webhook(webhook_id):
        webhook = db.get_webhook(webhook_id)
        if not webhook:
            return jsonify({"success": False, "message": "Webhook not found"}), 404
        ok, error = discord_client.send_raw_payload(webhook["url"], discord_client.build_support_payload())
        if ok:
            return jsonify({"success": True, "message": f"Support notification sent to {webhook['name']}"})
        return jsonify({"success": False, "message": error})

    @flask_app.route("/api/send-support-notification", methods=["POST"])
    def send_support_notification():
        webhooks = db.list_webhooks()
        if not webhooks:
            return jsonify({"success": False, "message": "No webhooks configured"})
        success_count = 0
        for wh in webhooks:
            ok, _ = discord_client.send_raw_payload(wh["url"], discord_client.build_support_payload())
            if ok:
                success_count += 1
        return jsonify({"success": success_count > 0, "message": f"Sent to {success_count} webhook(s)"})

    @flask_app.route("/api/clear-codes", methods=["POST"])
    def clear_codes():
        conn = db.get_connection()
        try:
            conn.execute("DELETE FROM codes")
            conn.commit()
        finally:
            conn.close()
        return jsonify({"success": True, "message": "Codes cleared"})


app = create_app()
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `pytest tests/ -v`
Expected: PASS (all tests across all modules, ~55+ total)

- [ ] **Step 6: Commit**

```bash
git add app/__init__.py tests/conftest.py tests/test_api.py
git commit -m "feat: wire Flask app factory with UUID webhook routes and auth gate"
```

---

## Task 8: Update `templates/index.html` for UUID-based webhook routes

**Files:**
- Modify: `templates/index.html`

**Interfaces:**
- Consumes: `/api/webhooks` (GET/POST/PUT/DELETE by UUID), `/api/webhooks/<id>/test`, `/api/webhooks/<id>/support` (Task 7)
- Produces: nothing consumed by later tasks

**Why this task exists:** the existing frontend JS is entirely index-based — `config.webhooks[index]`, `onclick="testWebhook(${index})"` — and currently gets its webhook list from `GET /api/config`. Task 7's routes intentionally moved webhooks to UUID-keyed `/api/webhooks/<id>` routes (this is the approved fix for the "index shifts on delete, two tabs edit the wrong webhook" bug) and `GET /api/config` no longer returns a `webhooks` field. Without this task, every webhook action in the current UI (edit, delete, test, support, toggle-game) would send stale/wrong identifiers or 404 — the app would look fine on load but webhook management would be silently broken. This is a contract fix, not a visual change — the UI redesign itself stays a separate, later spec.

There is no JS test harness in this project (no Playwright/Jest dependency), and adding one is out of scope for a foundation task — verify this task by running the app and exercising the UI by hand, per Step 6 below.

- [ ] **Step 1: Fetch webhooks separately in `loadConfig()`**

In `templates/index.html`, replace the `loadConfig` function (around line 1519):
```javascript
        async function loadConfig() {
            try {
                const response = await fetch('/api/config');
                config = await response.json();
                
                document.getElementById('checkInterval').value = config.check_interval || 300;
                document.getElementById('timezone').value = config.timezone || 'UTC';
                
                renderWebhooks();
            } catch (error) {
                showToast('Failed to load configuration', 'error');
            }
        }
```
with:
```javascript
        async function loadConfig() {
            try {
                const response = await fetch('/api/config');
                config = await response.json();
                
                document.getElementById('checkInterval').value = config.check_interval || 300;
                document.getElementById('timezone').value = config.timezone || 'UTC';
                
                const webhooksResponse = await fetch('/api/webhooks');
                const webhooksData = await webhooksResponse.json();
                config.webhooks = webhooksData.webhooks || [];
                
                renderWebhooks();
            } catch (error) {
                showToast('Failed to load configuration', 'error');
            }
        }
```

- [ ] **Step 2: Switch the state variable from index to id**

Replace (around line 1326-1328):
```javascript
        let config = {};
        let status = {};
        let editingWebhookIndex = null;
```
with:
```javascript
        let config = {};
        let status = {};
        let editingWebhookId = null;
```

- [ ] **Step 3: Switch `renderWebhooks()` onclick handlers to pass `webhook.id`**

In the `renderWebhooks()` function (around line 1571), the `webhooks.map((webhook, index) => { ... })` block currently interpolates `${index}` into five `onclick` handlers. Replace each of these five occurrences within that block:
- `onclick="testWebhook(${index})"` → `onclick="testWebhook('${webhook.id}')"`
- `onclick="sendSupportToWebhook(${index})"` → `onclick="sendSupportToWebhook('${webhook.id}')"`
- `onclick="openEditWebhookModal(${index})"` → `onclick="openEditWebhookModal('${webhook.id}')"`
- `onclick="removeWebhook(${index})"` → `onclick="removeWebhook('${webhook.id}')"`
- `onclick="toggleWebhookGame(${index}, '${gameKey}')"` → `onclick="toggleWebhookGame('${webhook.id}', '${gameKey}')"`

- [ ] **Step 4: Switch webhook management functions from index to id lookups**

Replace `openEditWebhookModal` (around line 1794):
```javascript
        function openEditWebhookModal(index) {
            const webhook = config.webhooks[index];
            if (!webhook) return;
            
            editingWebhookIndex = index;
```
with:
```javascript
        function openEditWebhookModal(id) {
            const webhook = config.webhooks.find(w => w.id === id);
            if (!webhook) return;
            
            editingWebhookId = id;
```

Replace `closeWebhookModal` (around line 1809):
```javascript
        function closeWebhookModal() {
            document.getElementById('webhookModal').classList.remove('show');
            editingWebhookIndex = null;
        }
```
with:
```javascript
        function closeWebhookModal() {
            document.getElementById('webhookModal').classList.remove('show');
            editingWebhookId = null;
        }
```

Also update `openAddWebhookModal` (around line 1783): `editingWebhookIndex = null;` → `editingWebhookId = null;`

Replace the request-dispatch block inside `saveWebhookFromModal` (around line 1833-1849):
```javascript
                let response;
                if (editingWebhookIndex !== null) {
                    // Update existing webhook
                    response = await fetch(`/api/webhooks/${editingWebhookIndex}`, {
                        method: 'PUT',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify(webhookData)
                    });
                } else {
                    // Add new webhook
                    response = await fetch('/api/webhooks', {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify(webhookData)
                    });
                }
                
                const result = await response.json();
                
                if (result.success) {
                    showToast(editingWebhookIndex !== null ? 'Webhook updated!' : 'Webhook added!', 'success');
```
with:
```javascript
                let response;
                if (editingWebhookId !== null) {
                    // Update existing webhook
                    response = await fetch(`/api/webhooks/${editingWebhookId}`, {
                        method: 'PUT',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify(webhookData)
                    });
                } else {
                    // Add new webhook
                    response = await fetch('/api/webhooks', {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify(webhookData)
                    });
                }
                
                const result = await response.json();
                
                if (result.success) {
                    showToast(editingWebhookId !== null ? 'Webhook updated!' : 'Webhook added!', 'success');
```

Replace `removeWebhook` (around line 1865):
```javascript
        async function removeWebhook(index) {
            if (!confirm('Are you sure you want to remove this webhook?')) {
                return;
            }
            
            try {
                const response = await fetch(`/api/webhooks/${index}`, {
                    method: 'DELETE'
                });
```
with:
```javascript
        async function removeWebhook(id) {
            if (!confirm('Are you sure you want to remove this webhook?')) {
                return;
            }
            
            try {
                const response = await fetch(`/api/webhooks/${id}`, {
                    method: 'DELETE'
                });
```

Replace `testWebhook` (around line 1888):
```javascript
        async function testWebhook(index) {
            try {
                const response = await fetch(`/api/webhooks/${index}/test`, {
                    method: 'POST'
                });
```
with:
```javascript
        async function testWebhook(id) {
            try {
                const response = await fetch(`/api/webhooks/${id}/test`, {
                    method: 'POST'
                });
```

Replace the support-modal block (around line 1906-1944):
```javascript
        // Per-webhook support modal
        let pendingWebhookSupportIndex = null;
        
        async function sendSupportToWebhook(index) {
            const webhook = config.webhooks[index];
            if (!webhook) return;
            
            pendingWebhookSupportIndex = index;
            document.getElementById('webhookSupportName').textContent = `"${webhook.name}"`;
            document.getElementById('webhookSupportModal').classList.add('show');
        }
        
        function closeWebhookSupportModal() {
            document.getElementById('webhookSupportModal').classList.remove('show');
            pendingWebhookSupportIndex = null;
        }
        
        async function confirmSendWebhookSupport() {
            if (pendingWebhookSupportIndex === null) return;
            
            const index = pendingWebhookSupportIndex;
            closeWebhookSupportModal();
            
            try {
                const response = await fetch(`/api/webhooks/${index}/support`, {
                    method: 'POST'
                });
```
with:
```javascript
        // Per-webhook support modal
        let pendingWebhookSupportId = null;
        
        async function sendSupportToWebhook(id) {
            const webhook = config.webhooks.find(w => w.id === id);
            if (!webhook) return;
            
            pendingWebhookSupportId = id;
            document.getElementById('webhookSupportName').textContent = `"${webhook.name}"`;
            document.getElementById('webhookSupportModal').classList.add('show');
        }
        
        function closeWebhookSupportModal() {
            document.getElementById('webhookSupportModal').classList.remove('show');
            pendingWebhookSupportId = null;
        }
        
        async function confirmSendWebhookSupport() {
            if (pendingWebhookSupportId === null) return;
            
            const id = pendingWebhookSupportId;
            closeWebhookSupportModal();
            
            try {
                const response = await fetch(`/api/webhooks/${id}/support`, {
                    method: 'POST'
                });
```

Replace `toggleWebhookGame` (around line 1946):
```javascript
        async function toggleWebhookGame(index, gameKey) {
            const webhook = config.webhooks[index];
            if (!webhook) return;
            
            const newGames = { ...webhook.games };
            newGames[gameKey] = !newGames[gameKey];
            
            try {
                const response = await fetch(`/api/webhooks/${index}`, {
                    method: 'PUT',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        name: webhook.name,
                        url: webhook.url,
                        games: newGames
                    })
                });
                
                const result = await response.json();
                
                if (result.success) {
                    config.webhooks[index].games = newGames;
                    renderWebhooks();
                    showToast(`${GAME_NAMES[gameKey]} ${newGames[gameKey] ? 'enabled' : 'disabled'}`, 'info');
                } else {
                    showToast(result.message || 'Failed to update', 'error');
                }
            } catch (error) {
                showToast('Failed to update webhook', 'error');
            }
        }
```
with:
```javascript
        async function toggleWebhookGame(id, gameKey) {
            const webhook = config.webhooks.find(w => w.id === id);
            if (!webhook) return;
            
            const newGames = { ...webhook.games };
            newGames[gameKey] = !newGames[gameKey];
            
            try {
                const response = await fetch(`/api/webhooks/${id}`, {
                    method: 'PUT',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        name: webhook.name,
                        url: webhook.url,
                        games: newGames
                    })
                });
                
                const result = await response.json();
                
                if (result.success) {
                    webhook.games = newGames;
                    renderWebhooks();
                    showToast(`${GAME_NAMES[gameKey]} ${newGames[gameKey] ? 'enabled' : 'disabled'}`, 'info');
                } else {
                    showToast(result.message || 'Failed to update', 'error');
                }
            } catch (error) {
                showToast('Failed to update webhook', 'error');
            }
        }
```

- [ ] **Step 5: Grep-verify no index-based webhook references remain**

Run: `grep -n "editingWebhookIndex\|pendingWebhookSupportIndex\|config\.webhooks\[" templates/index.html`
Expected: no matches.

- [ ] **Step 6: Manual verification**

Run: `DB_PATH=./scratch.db python -m app`, open `http://localhost:5000` in a browser:
1. Add a webhook → confirm it appears in the grid.
2. Toggle a game badge on that webhook → confirm it persists after a page refresh.
3. Click edit, change the name, save → confirm the new name shows.
4. Click test → confirm a toast appears (will report failure against a fake URL, that's fine — confirms the request reaches the backend with the right id).
5. Click the support (heart) button → confirm the confirmation modal opens and the webhook name in it is correct.
6. Delete the webhook → confirm it disappears and no console errors appear (open browser DevTools console while doing all of the above).

Stop the server and delete `scratch.db` afterward.

- [ ] **Step 7: Commit**

```bash
git add templates/index.html
git commit -m "fix: switch frontend webhook management from array index to UUID"
```

---

## Task 9: Delete legacy `app.py`, update Dockerfile/README run instructions

**Files:**
- Delete: `app.py`
- Modify: `Dockerfile`
- Create: `app/__main__.py`

**Interfaces:**
- Consumes: `create_app` (Task 7)
- Produces: `python -m app` as the local dev run command (replaces `python app.py`); `gunicorn app:app` still resolves via `app/__init__.py`'s module-level `app` object

- [ ] **Step 1: Delete the legacy root script**

```bash
git rm app.py
```

- [ ] **Step 2: Add a dev-server entrypoint for `python -m app`**

`app/__main__.py`:
```python
import os
from app import app

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=False)
```

- [ ] **Step 3: Update the Dockerfile to copy the package instead of the single file**

Modify `Dockerfile` — replace:
```dockerfile
COPY app.py .
COPY templates/ templates/
```
with:
```dockerfile
COPY app/ app/
COPY templates/ templates/
```

- [ ] **Step 4: Verify the app still boots**

Run: `python -m app` (in a venv with `requirements.txt` installed, with `DB_PATH` pointed at a scratch path, e.g. `DB_PATH=./scratch.db python -m app`)
Expected: server starts on port 5000 without traceback; `Ctrl+C` to stop, then delete `scratch.db`.

- [ ] **Step 5: Run full test suite once more**

Run: `pytest tests/ -v`
Expected: PASS (no regressions from the file move)

- [ ] **Step 6: Commit**

```bash
git add -A
git commit -m "chore: remove legacy app.py, add python -m app entrypoint, update Dockerfile COPY"
```

---

## Task 10: CI test gate

**Files:**
- Create: `.github/workflows/test.yml`
- Modify: `.github/workflows/docker-build.yml`

**Interfaces:**
- Consumes: `pytest.ini`, `requirements.txt`, `requirements-dev.txt` (prior tasks)
- Produces: a `test` job that `docker-build.yml`'s `build-and-push` job depends on

- [ ] **Step 1: Write the test workflow**

`.github/workflows/test.yml`:
```yaml
name: Tests

on:
  push:
    branches: [ main ]
  pull_request:
    branches: [ main ]

jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - name: Checkout code
        uses: actions/checkout@v4

      - name: Set up Python
        uses: actions/setup-python@v5
        with:
          python-version: '3.13'

      - name: Install dependencies
        run: |
          pip install -r requirements.txt -r requirements-dev.txt

      - name: Run tests
        run: pytest tests/ -v
```

- [ ] **Step 2: Gate the Docker build on the test job**

Modify `.github/workflows/docker-build.yml` — the `on:` block already triggers on `push`/`pull_request`/`workflow_run`; add a `test` job matching Step 1's content directly into this file (workflows can't `needs:` a job defined in a separate workflow file) and make `build-and-push` depend on it:

```yaml
name: Docker Build and Push

on:
  push:
    branches: [ main ]
    tags: [ 'v*' ]
  pull_request:
    branches: [ main ]
  workflow_run:
    workflows: ["Create Release"]
    types:
      - completed

jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - name: Checkout code
        uses: actions/checkout@v4
      - name: Set up Python
        uses: actions/setup-python@v5
        with:
          python-version: '3.13'
      - name: Install dependencies
        run: pip install -r requirements.txt -r requirements-dev.txt
      - name: Run tests
        run: pytest tests/ -v

  build-and-push:
    needs: test
    runs-on: ubuntu-latest

    steps:
      - name: Checkout code
        uses: actions/checkout@v4
        
      - name: Read version from file
        id: version
        run: |
          VERSION=$(cat version | tr -d '\n' | sed 's/^v//')
          echo "version=$VERSION" >> $GITHUB_OUTPUT
          echo "Found version: $VERSION"
        
      - name: Set up Docker Buildx
        uses: docker/setup-buildx-action@v3
        
      - name: Login to DockerHub
        if: github.event_name != 'pull_request'
        uses: docker/login-action@v3
        with:
          username: ${{ secrets.DOCKERHUB_USERNAME }}
          password: ${{ secrets.DOCKERHUB_TOKEN }}
          
      - name: Extract metadata
        id: meta
        uses: docker/metadata-action@v5
        with:
          images: theinfamoustoto/hoyolab-code-notifier
          tags: |
            type=raw,value=${{ steps.version.outputs.version }}
            type=raw,value=latest,enable={{is_default_branch}}
            
      - name: Build and push Docker image
        uses: docker/build-push-action@v5
        with:
          context: .
          platforms: linux/amd64,linux/arm64
          push: ${{ github.event_name != 'pull_request' }}
          tags: ${{ steps.meta.outputs.tags }}
          labels: ${{ steps.meta.outputs.labels }}
          cache-from: type=gha
          cache-to: type=gha,mode=max
```

Since `test.yml` and the `test` job inside `docker-build.yml` now duplicate the same steps, delete the standalone `.github/workflows/test.yml` from Step 1 — PRs get coverage from `docker-build.yml`'s `pull_request` trigger, and `main` pushes get it too. (This avoids running the exact same test suite twice per push.)

- [ ] **Step 2b: Remove the now-redundant standalone workflow**

```bash
git rm .github/workflows/test.yml
```

- [ ] **Step 3: Verify workflow YAML is well-formed**

Run: `python -c "import yaml; yaml.safe_load(open('.github/workflows/docker-build.yml'))"`
Expected: no exception raised (requires `pyyaml`; if not installed locally, visually re-check indentation instead — this is CI config, not app code, so no pytest coverage applies).

- [ ] **Step 4: Commit**

```bash
git add .github/workflows/docker-build.yml
git commit -m "ci: gate Docker image build on pytest suite passing"
```

---

## Task 11: Documentation updates

**Files:**
- Modify: `README.md`
- Modify: `config.example.json`
- Modify: `docker-compose.yml`
- Modify: `docker-compose.local.yml`

**Interfaces:**
- Consumes: nothing (docs only)
- Produces: nothing consumed by later tasks (this plan ends here)

- [ ] **Step 1: Update `config.example.json` to drop the removed top-level fields and note the DB migration**

Replace `config.example.json`:
```json
{
  "_comment": "This file is only used to seed a legacy JSON config; on first boot it is migrated into data/app.db and renamed to config.json.bak. New installs should configure everything through the web UI instead.",
  "webhooks": [
    {
      "name": "Main Server",
      "url": "https://discord.com/api/webhooks/YOUR_WEBHOOK_ID/YOUR_WEBHOOK_TOKEN",
      "games": {
        "genshin": true,
        "starrail": true,
        "zenless": true
      }
    }
  ],
  "check_interval": 300,
  "timezone": "UTC"
}
```

- [ ] **Step 2: Add `AUTH_TOKEN` and `DB_PATH` to both compose files**

In `docker-compose.yml` and `docker-compose.local.yml`, update the `environment:` block to:
```yaml
    environment:
      - DB_PATH=/app/data/app.db
      - CONFIG_PATH=/app/data/config.json
      - CODES_PATH=/app/data/sent_codes.json
      - PORT=5000
      # - AUTH_TOKEN=changeme   # uncomment and set to require login for the web UI/API
```
Also remove the obsolete `version: '3.8'` line from the top of both files (Compose Specification no longer requires it and modern Docker Compose warns on it).

- [ ] **Step 3: Update README — run instructions, env vars, telemetry, auth**

In `README.md`:
- Under "Manual Installation," change `python app.py` to `python -m app`.
- In the "Environment Variables" table, add rows for `DB_PATH` (default `/app/data/app.db`, "Path to SQLite database") and `AUTH_TOKEN` (default unset, "Shared token required to access the web UI/API; if unset, the app is unauthenticated — restrict network access accordingly").
- Add a new "## Telemetry" section (placed after "## Data Persistence"):
  ```markdown
  ## Telemetry

  By default, this instance sends **nothing** to any third-party backend.
  The Statistics dashboard is computed entirely from your local
  `data/app.db`.

  If you opt in via Settings (or by setting `"telemetry_enabled": true`),
  each newly discovered code's game, code string, rewards, and expiration
  date are POSTed to `hoyolab-backend.satrawi.com` to contribute to the
  aggregate community statistics dashboard. No webhook URLs, IPs, or other
  identifying information are sent.
  ```
- Under "Data Persistence," change the bullet list from `config.json` / `sent_codes.json` to:
  ```markdown
  - `app.db` - SQLite database (config, webhooks, discovered codes, delivery history)
  - `config.json.bak` / `sent_codes.json.bak` - renamed originals, kept after a one-time migration from a pre-1.7.0 install
  ```

- [ ] **Step 4: Commit**

```bash
git add README.md config.example.json docker-compose.yml docker-compose.local.yml
git commit -m "docs: update README/compose files for SQLite, auth, and telemetry changes"
```

---

## Final verification (run after all tasks complete)

- [ ] Run: `pytest tests/ -v` — expect all tests passing, zero skips.
- [ ] Run: `DB_PATH=./scratch.db python -m app`, visit `http://localhost:5000`, confirm the page loads, add a webhook via the UI, confirm the "no auth configured" warning appears somewhere reachable (banner or console log — full UI banner wiring is part of the separate UI redesign spec; for this phase, confirming the `/api/auth/status` response and server log line is sufficient). Delete `scratch.db` after.
- [ ] Run: `docker build -t hoyolab-notifier-test .` — expect a successful build.
- [ ] Confirm `git log --oneline` shows one commit per task (11 commits total for this plan).
