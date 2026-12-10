#!/usr/bin/env python3
"""
HoYoLab Code Notifier
Fetches new redemption codes and sends Discord webhook notifications
"""

import json
import os
import time
import threading
import hashlib
import re
import io
import csv
import tempfile
import uuid
from urllib.parse import urlsplit
import requests
from flask import Flask, render_template, request, jsonify, Response
from security import SUPPORTED_GAMES, configure_security, normalize_webhooks, post_discord_webhook
from datetime import datetime, timedelta
from dateutil import parser as date_parser
from dateutil.tz import tzutc
import pytz

app = Flask(__name__)
configure_security(app)

# Paths
CONFIG_PATH = os.environ.get('CONFIG_PATH', '/app/data/config.json')
CODES_PATH = os.environ.get('CODES_PATH', '/app/data/sent_codes.json')

# Code APIs (hoyoverse-api instances), queried in order and merged, so one being
# down doesn't stop notifications. Each serves {base}/{slug}/codes.
CODES_API_BASES = [
    b.strip().rstrip('/')
    for b in os.environ.get(
        'CODES_API_BASES',
        'https://api.ennead.cc/mihoyo,https://api.satrawi.com/hoyolab',
    ).split(',')
    if b.strip()
]

# Static game data (not user configurable)
GAMES_DATA = {
    "genshin": {
        "name": "Genshin Impact",
        "api_slug": "genshin",
        "redeem_url": "https://genshin.hoyoverse.com/en/gift?code=",
        "hoyolab_game_id": 2
    },
    "starrail": {
        "name": "Honkai: Star Rail",
        "api_slug": "starrail",
        "redeem_url": "https://hsr.hoyoverse.com/gift?code=",
        "hoyolab_game_id": 6
    },
    "zenless": {
        "name": "Zenless Zone Zero",
        "api_slug": "zenless",
        "redeem_url": "https://zenless.hoyoverse.com/redemption?code=",
        "hoyolab_game_id": 8
    },
    "planet": {
        "name": "Petit Planet",
        # Upstream hoyoverse-api's slug; served by api.satrawi.com/hoyolab now and by
        # api.ennead.cc once it deploys.
        "api_slug": "petitplanet",
        "redeem_url": "https://planet.hoyoverse.com/en-us/redeem?code=",
        "hoyolab_game_id": 10
    }
}
if set(GAMES_DATA) != set(SUPPORTED_GAMES):
    raise RuntimeError("GAMES_DATA and security.SUPPORTED_GAMES must list the same games")

# Official HoYoLab game page; lists live codes (exchange_group) during livestreams
HOYOLAB_CODES_URL = "https://bbs-api-os.hoyolab.com/community/painter/wapi/circle/channel/guide/material?game_id={}"

# Default configuration (user settings only)
DEFAULT_CONFIG = {
    "webhooks": [],  # List of webhook configs: [{name, url, games: {genshin: true, ...}}]
    "check_interval": 300,  # 5 minutes
    "timezone": "UTC",  # Timezone for displaying expiration times (e.g., "Europe/Paris", "America/New_York", "Asia/Tokyo")
}

# Global state
config = {}
sent_codes = {}
code_expiration_data = {}
code_seen_at = {}
delivered_by_webhook = {}
last_check_at = None
check_lock = threading.Lock()
checker_thread = None
stop_checker = threading.Event()


def ensure_data_dir():
    """Ensure data directory exists"""
    data_dir = os.path.dirname(CONFIG_PATH)
    if data_dir and not os.path.exists(data_dir):
        os.makedirs(data_dir, exist_ok=True)


def atomic_json_write(path, data):
    """Persist JSON safely without exposing secrets to other local users."""
    directory = os.path.dirname(path) or "."
    os.makedirs(directory, exist_ok=True)
    temp_name = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=directory, delete=False) as tmp:
            temp_name = tmp.name
            os.chmod(temp_name, 0o600)
            json.dump(data, tmp, indent=2)
        os.replace(temp_name, path)
    finally:
        if temp_name and os.path.exists(temp_name):
            os.unlink(temp_name)


def json_error(message, status=400):
    return jsonify({"success": False, "message": message}), status


def load_config():
    """Load configuration from file"""
    global config
    ensure_data_dir()
    
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, 'r') as f:
                config = json.load(f)
                # Merge with defaults for any missing keys
                for key, value in DEFAULT_CONFIG.items():
                    if key not in config:
                        config[key] = value
                
                # Migrate old config format to new format
                if "webhook_url" in config and config["webhook_url"]:
                    # Old format had single webhook_url, migrate it
                    old_url = config["webhook_url"]
                    old_games = config.get("games", {"genshin": True, "starrail": True, "zenless": True})
                    if not config.get("webhooks") or not isinstance(config["webhooks"], list):
                        config["webhooks"] = [{
                            "name": "Main Webhook",
                            "url": old_url,
                            "games": old_games
                        }]
                    del config["webhook_url"]
                    if "games" in config:
                        del config["games"]
                    save_config()
                
                # Ensure webhooks is a list
                if not isinstance(config.get("webhooks"), list):
                    config["webhooks"] = []
                    
        except Exception as e:
            print(f"Error loading config: {e}")
            config = json.loads(json.dumps(DEFAULT_CONFIG))
    else:
        config = json.loads(json.dumps(DEFAULT_CONFIG))
        save_config()
    
    return config


def save_config():
    """Save configuration to file"""
    ensure_data_dir()
    atomic_json_write(CONFIG_PATH, config)


def load_sent_codes():
    """Load sent codes from file"""
    global sent_codes, code_expiration_data, code_seen_at, delivered_by_webhook
    code_seen_at = {}
    delivered_by_webhook = {}
    ensure_data_dir()
    
    if os.path.exists(CODES_PATH):
        try:
            with open(CODES_PATH, 'r') as f:
                data = json.load(f)
                # Support both old format (just codes) and new format (with expiration)
                if isinstance(data, dict):
                    # Check if it's new format with expiration data
                    if "codes" in data and "expiration" in data:
                        sent_codes = data["codes"]
                        code_expiration_data = data["expiration"]
                        code_seen_at = data.get("seen_at", {})
                        delivered_by_webhook = data.get("delivered", {})
                    else:
                        # Old format - just game: [codes] structure
                        sent_codes = data
                        code_expiration_data = {k: {} for k in GAMES_DATA}
                else:
                    sent_codes = {k: [] for k in GAMES_DATA}
                    code_expiration_data = {k: {} for k in GAMES_DATA}
        except Exception as e:
            print(f"Error loading sent codes: {e}")
            sent_codes = {k: [] for k in GAMES_DATA}
            code_expiration_data = {k: {} for k in GAMES_DATA}
    else:
        sent_codes = {k: [] for k in GAMES_DATA}
        code_expiration_data = {k: {} for k in GAMES_DATA}
        save_sent_codes()
    
    return sent_codes


def save_sent_codes():
    """Save sent codes to file"""
    ensure_data_dir()
    data = {
        "codes": sent_codes,
        "expiration": code_expiration_data,
        "seen_at": code_seen_at,
        "delivered": delivered_by_webhook,
    }
    atomic_json_write(CODES_PATH, data)


def fetch_codes(game_key):
    """Fetch codes for a game from every source it has, deduplicated by code"""
    game_data = GAMES_DATA.get(game_key, {})
    codes = []
    if game_data.get("api_slug"):
        for base in CODES_API_BASES:
            codes += fetch_api_codes(game_key, f"{base}/{game_data['api_slug']}/codes")
    if game_data.get("hoyolab_game_id"):
        codes += fetch_hoyolab_codes(game_key, game_data["hoyolab_game_id"])

    seen = set()
    unique = []
    for code_data in codes:
        code = str(code_data.get("code", "")).upper()
        if code and code not in seen:
            seen.add(code)
            unique.append(code_data)
    return unique


def fetch_api_codes(game_key, api_url):
    """Fetch active codes from one hoyoverse-api instance"""
    try:
        response = requests.get(api_url, headers={
            "User-Agent": "HoyoLabCodeNotifier/1.0"
        }, timeout=10, allow_redirects=False)
        
        if response.status_code != 200:
            print(f"{api_url} returned {response.status_code} for {game_key}")
            return []

        data = response.json()
        codes = data.get("active", [])

        if not isinstance(codes, list):
            print(f"Invalid data format for {game_key}")
            return []

        return codes
    except Exception as e:
        print(f"Error fetching codes for {game_key}: {e}")
        return []


def parse_hoyolab_codes(data):
    """Extract active codes from a HoYoLab material response"""
    codes = []
    for module in (data.get("data") or {}).get("modules") or []:
        group = module.get("exchange_group") or {}
        for bonus in group.get("bonuses") or []:
            code = bonus.get("exchange_code")
            if code and bonus.get("code_status", "ON") == "ON":
                codes.append({"code": code, "rewards": []})
    return codes


def fetch_hoyolab_codes(game_key, game_id):
    """Fetch live codes from HoYoLab's official game page"""
    try:
        response = requests.get(HOYOLAB_CODES_URL.format(game_id), headers={
            "User-Agent": "HoyoLabCodeNotifier/1.0",
            "x-rpc-language": "en-us",
            "x-rpc-client_type": "4",
            "x-rpc-app_version": "2.42.0"
        }, timeout=10)
        data = response.json()
        if data.get("retcode") != 0:
            print(f"HoYoLab returned retcode {data.get('retcode')} for {game_key}")
            return []
        return parse_hoyolab_codes(data)
    except Exception as e:
        print(f"Error fetching HoYoLab codes for {game_key}: {e}")
        return []


def parse_expiration_date(code_data):
    """Parse expiration date from code data"""
    # Try different possible field names for expiration
    expiration_fields = ["expiration", "expires", "expire_date", "expiry", "valid_until", "end_date"]
    
    for field in expiration_fields:
        if field in code_data and code_data[field]:
            try:
                exp_value = code_data[field]
                if isinstance(exp_value, str):
                    return date_parser.parse(exp_value)
                elif isinstance(exp_value, (int, float)):
                    # Unix timestamp
                    return datetime.fromtimestamp(exp_value, tz=tzutc())
            except (ValueError, OverflowError, TypeError):
                continue
    return None


def get_expiration_status(expiration_date):
    """Get expiration status and urgency level"""
    if not expiration_date:
        return {"status": "unknown", "urgency": "normal", "text": "No expiration info"}
    
    now = datetime.now(tzutc()) if expiration_date.tzinfo else datetime.now()
    time_left = expiration_date - now
    
    if time_left.total_seconds() <= 0:
        return {"status": "expired", "urgency": "expired", "text": "Expired"}
    
    hours_left = time_left.total_seconds() / 3600
    
    # Less than 48 hours = critical (red)
    if hours_left <= 48:
        if hours_left < 1:
            mins = int(time_left.total_seconds() / 60)
            return {"status": "expiring", "urgency": "critical", "text": f"Expires in {mins}m"}
        return {"status": "expiring", "urgency": "critical", "text": f"Expires in {int(hours_left)}h"}
    elif hours_left <= 72:
        return {"status": "active", "urgency": "soon", "text": f"Expires in {int(hours_left)}h"}
    else:
        days_left = int(time_left.days)
        return {"status": "active", "urgency": "normal", "text": f"Expires in {days_left}d"}


def get_user_timezone():
    """Get the configured timezone"""
    tz_name = config.get("timezone", "UTC")
    try:
        return pytz.timezone(tz_name)
    except:
        return pytz.UTC


def format_expiration_for_discord(expiration_date):
    """Format expiration date for Discord embed with timezone-aware date/time"""
    if not expiration_date:
        return ""
    
    status = get_expiration_status(expiration_date)
    
    # Convert to user's timezone for display
    user_tz = get_user_timezone()
    if expiration_date.tzinfo is None:
        expiration_date = pytz.UTC.localize(expiration_date)
    local_exp = expiration_date.astimezone(user_tz)
    
    # Format the date/time
    formatted_time = local_exp.strftime("%b %d, %Y at %H:%M")
    tz_abbr = local_exp.strftime("%Z")
    
    # Use red for codes expiring within 48 hours
    if status["urgency"] == "critical":
        return f"\n\n🔴 **EXPIRING SOON!**\n⏰ Expires: **{formatted_time} {tz_abbr}** ({status['text']})"
    elif status["urgency"] == "expired":
        return f"\n\n⚫ **EXPIRED**"
    else:
        urgency_emoji = {
            "soon": "🟠",
            "normal": "🟢"
        }
        emoji = urgency_emoji.get(status["urgency"], "🟢")
        return f"\n\n{emoji} ⏰ Expires: **{formatted_time} {tz_abbr}**"


def send_discord_notification(game_key, code_data):
    """Send Discord webhook notification to all configured webhooks"""
    # Get all webhook URLs for this game
    webhook_urls = get_webhooks_for_game(game_key)
    
    if not webhook_urls:
        print(f"No webhook URLs configured for {game_key}")
        return False
    
    game_data = GAMES_DATA.get(game_key, {})
    game_name = game_data.get("name", game_key)
    redeem_url = game_data.get("redeem_url", "")
    code = code_data.get("code", "")
    rewards = code_data.get("rewards", [])
    
    # Parse and store expiration date
    expiration_date = parse_expiration_date(code_data)
    expiration_text = format_expiration_for_discord(expiration_date)
    
    # Store expiration data
    if expiration_date:
        if game_key not in code_expiration_data:
            code_expiration_data[game_key] = {}
        code_expiration_data[game_key][code] = expiration_date.isoformat()
    
    # Game-specific mascot names and avatars
    mascot_data = {
        "genshin": {
            "name": "Paimon",
            "avatar": "https://fastcdn.hoyoverse.com/static-resource-v2/2023/11/08/9db76fb146f82c045bc276956f86e047_6878380451593228482.png"
        },
        "starrail": {
            "name": "PomPom",
            "avatar": "https://fastcdn.hoyoverse.com/static-resource-v2/2025/09/24/de09aa694c26b87448cf03af683e3109_6737621355140099473.jpg"
        },
        "zenless": {
            "name": "Eous",
            "avatar": "https://hyl-static-res-prod.hoyolab.com/communityweb/business/nap.png"
        },
        "planet": {
            "name": "Petit Planet",
            "avatar": "https://fastcdn.hoyoverse.com/static-resource-v2/2025/09/24/aada3336beaad91e73997f6648a80e54_8862525620124846948.png"
        }
    }
    
    mascot = mascot_data.get(game_key, {"name": "HoYoLab", "avatar": ""})
    
    # Build reward string
    reward_str = ""
    if rewards:
        reward_items = []
        for reward in rewards:
            if isinstance(reward, dict):
                name = reward.get("name", "Unknown")
                count = reward.get("count", 1)
                reward_items.append(f"{name} x{count}")
            else:
                reward_items.append(str(reward))
        reward_str = "\n**Rewards:** " + ", ".join(reward_items)
    
    if redeem_url:
        redeem_text = f"**Redeem Link:**\n{redeem_url}{code}"
    else:
        redeem_text = "**Redeem in-game:** Settings > Account > Redemption Code"

    # Create embed for Discord
    embed = {
        "title": f"🎁 New Code Available for {game_name}!",
        "description": f"**Code:** `{code}`{reward_str}\n\n{redeem_text}{expiration_text}",
        "color": get_game_color(game_key),
        "timestamp": datetime.now(tzutc()).isoformat(),
        "footer": {
            "text": "HoYoLab Code Notifier"
        }
    }
    
    payload = {
        "username": mascot["name"],
        "avatar_url": mascot["avatar"],
        "embeds": [embed]
    }
    
    # A failed destination is retried without duplicating successful sends.
    delivery_key = f"{game_key}:{code}"
    delivered = set(delivered_by_webhook.get(delivery_key, []))
    expected = {hashlib.sha256(url.encode()).hexdigest() for url in webhook_urls}
    for webhook_url in webhook_urls:
        destination = hashlib.sha256(webhook_url.encode()).hexdigest()
        if destination in delivered:
            continue
        try:
            response = post_discord_webhook(webhook_url, payload)
            if response.status_code in (200, 204):
                delivered.add(destination)
                delivered_by_webhook[delivery_key] = sorted(delivered)
                save_sent_codes()
                print(f"Delivered {game_name} code {code}")
            else:
                print(f"Discord returned HTTP {response.status_code} for {game_name}")
        except (ValueError, requests.RequestException):
            print(f"Could not deliver notification for {game_name}")
        if len(webhook_urls) > 1:
            time.sleep(0.5)
    if delivered and not stats_reported.get(delivery_key):
        report_to_stats_service(game_key, code, reward_str, expiration_date, len(delivered))
        stats_reported[delivery_key] = True
    return expected.issubset(delivered)


STATS_SERVICE_URL = os.environ.get(
    "STATS_SERVICE_URL", "https://hoyolab-backend.satrawi.com/api/webhook/code-discovered")
stats_reported = {}


def instance_id():
    """Random anonymous id for this install, so the stats service can count installs."""
    path = os.path.join(os.path.dirname(CONFIG_PATH) or ".", "instance_id")
    try:
        with open(path, encoding="utf-8") as f:
            value = f.read().strip()
        if re.fullmatch(r"[0-9a-f]{32}", value):
            return value
    except OSError:
        pass
    value = uuid.uuid4().hex
    ensure_data_dir()
    with open(path, "w", encoding="utf-8") as f:
        f.write(value + "\n")
    return value


def report_to_stats_service(game_key, code, reward_str, expiration_date, recipients=1):
    """Best effort: the dashboard's own stats are local; this feeds the shared stats service."""
    if not STATS_SERVICE_URL:
        return
    try:
        requests.post(STATS_SERVICE_URL, json={
            "instance_id": instance_id(),
            "recipients": recipients,
            # Channels this install serves across all games, so the shared count
            # does not shrink to the last code's game.
            "channels": len({w.get("url") for w in config.get("webhooks", [])
                             if isinstance(w, dict) and w.get("url") and any(w.get("games", {}).values())}),
            "game": game_key,
            "code": code,
            "rewards": reward_str.replace("\n**Rewards:** ", "") if reward_str else "",
            "expiration_date": expiration_date.isoformat() if expiration_date else None,
        }, timeout=5, allow_redirects=False)
    except requests.RequestException:
        print(f"Could not report {code} to the statistics service")


def get_webhooks_for_game(game_key):
    """Get all webhook URLs that have this game enabled"""
    webhook_urls = []
    
    webhooks = config.get("webhooks", [])
    for webhook in webhooks:
        if isinstance(webhook, dict):
            url = webhook.get("url", "")
            games = webhook.get("games", {})
            # Check if this game is enabled for this webhook
            if url and games.get(game_key, False):
                webhook_urls.append(url)
    
    return webhook_urls


def get_game_color(game_key):
    """Get embed color for each game"""
    colors = {
        "genshin": 0x00BFFF,    # Light blue
        "starrail": 0x9B59B6,   # Purple
        "zenless": 0xF1C40F,    # Yellow
        "planet": 0x7ED957      # Green
    }
    return colors.get(game_key, 0x7289DA)


def check_and_notify():
    """Only one scan may run at a time, including manual triggers."""
    if not check_lock.acquire(blocking=False):
        return False
    try:
        _perform_check()
    finally:
        check_lock.release()
    return True


def _perform_check():
    global sent_codes, last_check_at
    print(f"[{datetime.now()}] Checking for new codes...")
    
    for game_key in GAMES_DATA:
        # Check if any webhook has this game enabled
        webhook_urls = get_webhooks_for_game(game_key)
        if not webhook_urls:
            continue
        
        codes = fetch_codes(game_key)
        game_sent = sent_codes.get(game_key, [])
        
        for code_data in codes:
            if not isinstance(code_data, dict):
                continue
            raw_code = code_data.get("code", "")
            code = raw_code.strip().upper() if isinstance(raw_code, str) else ""
            if not re.fullmatch(r"[A-Z0-9_-]{3,128}", code):
                continue
            if code not in game_sent:
                print(f"New code found for {game_key}: {code}")
                
                if send_discord_notification(game_key, {**code_data, "code": code}):
                    if game_key not in sent_codes:
                        sent_codes[game_key] = []
                    sent_codes[game_key].append(code)
                    code_seen_at.setdefault(game_key, {})[code] = datetime.now(tzutc()).isoformat()
                    save_sent_codes()
                
                # Rate limit: wait between notifications
                time.sleep(2)

    last_check_at = datetime.now(tzutc()).isoformat()


def checker_loop():
    """Background thread for periodic code checking"""
    while not stop_checker.is_set():
        try:
            check_and_notify()
        except Exception as e:
            print(f"Error in checker loop: {e}")
        
        interval = config.get("check_interval", 300)
        stop_checker.wait(interval)


def start_checker():
    """Start the background checker thread"""
    global checker_thread, stop_checker
    
    stop_checker.clear()
    checker_thread = threading.Thread(target=checker_loop, daemon=True)
    checker_thread.start()
    print("Code checker started")


# Flask Routes
@app.route('/health')
def health():
    return jsonify({"status": "ok"})


@app.route('/')
def index():
    """Main page"""
    return render_template('index.html')


@app.route('/api/config', methods=['GET'])
def get_config():
    """Get current configuration"""
    # Get game info for GUI
    games_info = {}
    for game_key, game_data in GAMES_DATA.items():
        games_info[game_key] = {
            "name": game_data["name"],
            "redeem_url": game_data.get("redeem_url", "")
        }
    
    return jsonify({
        "webhooks": config.get("webhooks", []),
        "check_interval": config.get("check_interval", 300),
        "timezone": config.get("timezone", "UTC"),
        "games_info": games_info
    })


@app.route('/api/config', methods=['POST'])
def update_config():
    """Update configuration"""
    global config
    
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return json_error("Expected a JSON object")
    patch = {}
    if "check_interval" in data:
        try:
            interval = int(data["check_interval"])
        except (ValueError, TypeError):
            return json_error("Check interval must be an integer")
        if isinstance(data["check_interval"], bool) or not 60 <= interval <= 86400:
            return json_error("Check interval must be between 60 and 86400 seconds")
        patch["check_interval"] = interval
    if "timezone" in data:
        try:
            pytz.timezone(data["timezone"])
        except (ValueError, TypeError, pytz.UnknownTimeZoneError):
            return json_error("Unknown timezone")
        patch["timezone"] = data["timezone"]
    if "webhooks" in data:
        try:
            patch["webhooks"] = normalize_webhooks(data["webhooks"])
        except ValueError as error:
            return json_error(str(error))
    config.update(patch)
    save_config()
    return jsonify({"success": True, "message": "Configuration saved"})


@app.route('/api/status', methods=['GET'])
def get_status():
    """Get current status"""
    # Avoid reloading disk during an in-flight notification send.
    
    # Build codes with expiration info for the UI
    codes_with_expiration = {}
    user_tz = get_user_timezone()
    
    for game_key in GAMES_DATA:
        game_codes = sent_codes.get(game_key, [])
        game_exp = code_expiration_data.get(game_key, {})
        codes_with_expiration[game_key] = []
        
        for code in game_codes:
            code_info = {"code": code, "seen_at": code_seen_at.get(game_key, {}).get(code)}
            if code in game_exp:
                try:
                    exp_date = date_parser.parse(game_exp[code])
                    status = get_expiration_status(exp_date)
                    
                    # Format expiration time in user's timezone
                    if exp_date.tzinfo is None:
                        exp_date = pytz.UTC.localize(exp_date)
                    local_exp = exp_date.astimezone(user_tz)
                    formatted_time = local_exp.strftime("%b %d, %Y at %H:%M %Z")
                    
                    code_info["expiration"] = game_exp[code]
                    code_info["expiration_formatted"] = formatted_time
                    code_info["expiration_status"] = status
                except:
                    code_info["expiration_status"] = {"status": "unknown", "urgency": "normal", "text": "No expiration info"}
            else:
                code_info["expiration_status"] = {"status": "unknown", "urgency": "normal", "text": "No expiration info"}
            
            codes_with_expiration[game_key].append(code_info)
    
    return jsonify({
        "sent_codes": sent_codes,
        "codes_with_expiration": codes_with_expiration,
        "recipients": recipient_stats(),
        "checker_running": checker_thread is not None and checker_thread.is_alive(),
        "last_check": last_check_at
    })


def recipient_stats():
    """Deliveries per recipient (in config order), from the per-webhook delivery log.

    Codes sent before per-recipient tracking existed have no delivery record,
    so they count in the global stats only. "last" is when the code was found,
    which is within one check interval of its delivery.
    """
    tracked = {}
    for key, hashes in delivered_by_webhook.items():
        game, _, code = key.partition(":")
        seen = code_seen_at.get(game, {}).get(code)
        for digest in hashes:
            entry = tracked.setdefault(digest, {"total": 0, "by_game": {}, "last": None})
            entry["total"] += 1
            entry["by_game"][game] = entry["by_game"].get(game, 0) + 1
            if seen and (entry["last"] is None or seen > entry["last"]):
                entry["last"] = seen
    seen_dates = [d for values in code_seen_at.values() if isinstance(values, dict) for d in values.values()]
    return {
        "since": min(seen_dates) if seen_dates else None,
        "items": [
            tracked.get(hashlib.sha256(w.get("url", "").encode()).hexdigest(),
                        {"total": 0, "by_game": {}, "last": None})
            for w in config.get("webhooks", [])
        ],
    }


def _dated_codes():
    """Yield UTC discovery timestamps; migrated legacy codes have unknown dates."""
    for game, values in code_seen_at.items():
        if game not in GAMES_DATA or not isinstance(values, dict):
            continue
        for code, raw_date in values.items():
            try:
                seen = date_parser.parse(raw_date)
                if seen.tzinfo is None:
                    seen = pytz.UTC.localize(seen)
                yield game, code, seen.astimezone(pytz.UTC)
            except (ValueError, TypeError, OverflowError):
                continue


@app.route('/api/dashboard-summary')
def dashboard_summary():
    counts = {game: len(sent_codes.get(game, [])) for game in GAMES_DATA}
    now = datetime.now(tzutc())
    dated = [date for _game, _code, date in _dated_codes()]
    return jsonify({
        "total_codes": sum(counts.values()),
        "codes_this_week": sum(1 for date in dated if now - timedelta(days=7) <= date <= now),
        "codes_this_month": sum(1 for date in dated if date.year == now.year and date.month == now.month),
        "by_game": {
            game: {"name": data["name"], "count": counts[game]}
            for game, data in GAMES_DATA.items()
        },
    })


_community_cache = {"at": 0, "data": None}


@app.route('/api/community')
def community_stats():
    """Installs and channels across everyone running the notifier, from the stats service."""
    if not STATS_SERVICE_URL:
        return json_error("The statistics service is turned off", 404)
    if time.time() - _community_cache["at"] > 300:
        base = urlsplit(STATS_SERVICE_URL)
        try:
            response = requests.get(f"{base.scheme}://{base.netloc}/api/community", timeout=5, allow_redirects=False)
            response.raise_for_status()
            _community_cache.update(at=time.time(), data=response.json())
        except (requests.RequestException, ValueError):
            _community_cache["at"] = time.time()  # wait before retrying a down service
            if _community_cache["data"] is None:
                return json_error("The statistics service is unreachable", 502)
    return jsonify(_community_cache["data"])


@app.route('/api/statistics/frequency')
def frequency_stats():
    try:
        days = int(request.args.get("days", "30"))
    except ValueError:
        return json_error("Days must be an integer")
    if not 1 <= days <= 365:
        return json_error("Days must be between 1 and 365")
    today = datetime.now(tzutc()).date()
    counts = {}
    for _game, _code, date in _dated_codes():
        day = date.date()
        counts[day] = counts.get(day, 0) + 1
    return jsonify({"daily": [
        {"date": (today - timedelta(days=i)).isoformat(), "count": counts.get(today - timedelta(days=i), 0)}
        for i in reversed(range(days))
    ]})


@app.route('/api/export/json')
def export_json():
    return jsonify({
        "codes": sent_codes,
        "expiration": code_expiration_data,
        "seen_at": code_seen_at,
    })


@app.route('/api/export/csv')
def export_csv():
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["game", "code", "seen_at", "expiration"])
    for game in GAMES_DATA:
        for code in sent_codes.get(game, []):
            writer.writerow([
                game, code, code_seen_at.get(game, {}).get(code, ""),
                code_expiration_data.get(game, {}).get(code, ""),
            ])
    return Response(
        output.getvalue(), mimetype="text/csv",
        headers={"Content-Disposition": "attachment; filename=hoyolab-codes.csv"},
    )


@app.route('/api/check-now', methods=['POST'])
def check_now():
    """Manually trigger a code check"""
    if check_lock.locked():
        return json_error("A code check is already running", 409)
    threading.Thread(target=check_and_notify, daemon=True).start()
    return jsonify({"success": True, "message": "Check triggered"})


@app.route('/api/test-webhook', methods=['POST'])
def test_webhook():
    """Test all webhooks or a specific one"""
    data = request.get_json(silent=True) or {}
    if not isinstance(data, dict):
        return json_error("Expected a JSON object")
    webhook_url = data.get("webhook_url")
    
    if webhook_url:
        # Test a specific URL provided in the request
        webhook_urls = [webhook_url]
    else:
        # Test all configured webhooks
        webhooks = config.get("webhooks", [])
        webhook_urls = [w.get("url") for w in webhooks if w.get("url")]
    
    if not webhook_urls:
        return jsonify({"success": False, "message": "No webhook URLs configured"})
    
    payload = {
        "username": "Paimon",
        "avatar_url": "https://fastcdn.hoyoverse.com/static-resource-v2/2023/11/08/9db76fb146f82c045bc276956f86e047_6878380451593228482.png",
        "embeds": [{
            "title": "🔔 Test Notification",
            "description": "HoYoLab Code Notifier is configured correctly!",
            "color": 0x2ECC71,
            "timestamp": datetime.now(tzutc()).isoformat()
        }]
    }
    
    success_count = 0
    errors = []
    
    for url in webhook_urls:
        try:
            response = post_discord_webhook(url, payload)
            if response.status_code in [200, 204]:
                success_count += 1
            else:
                errors.append(f"Webhook returned {response.status_code}")
        except Exception as e:
            errors.append("Invalid Discord URL or delivery failed")
    
    if success_count > 0:
        msg = f"Test notification sent to {success_count} webhook(s)"
        if errors:
            msg += f" ({len(errors)} failed)"
        return jsonify({"success": True, "message": msg})
    else:
        return jsonify({"success": False, "message": f"All webhooks failed: {', '.join(errors[:3])}"})


@app.route('/api/webhooks', methods=['GET'])
def get_webhooks():
    """Get all webhooks"""
    return jsonify({"webhooks": config.get("webhooks", [])})


@app.route('/api/webhooks', methods=['POST'])
def add_webhook():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return json_error("Expected a JSON object")
    try:
        candidate = normalize_webhooks(config.get("webhooks", []) + [data])
    except ValueError as error:
        return json_error(str(error))
    config["webhooks"] = candidate
    save_config()
    return jsonify({"success": True, "message": "Webhook added"})


@app.route('/api/webhooks/<int:index>', methods=['PUT'])
def update_webhook(index):
    webhooks = config.get("webhooks", [])
    if index >= len(webhooks):
        return json_error("Invalid webhook index")
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return json_error("Expected a JSON object")
    try:
        candidate = list(webhooks)
        candidate[index] = {**candidate[index], **data}
        candidate = normalize_webhooks(candidate)
    except ValueError as error:
        return json_error(str(error))
    config["webhooks"] = candidate
    save_config()
    return jsonify({"success": True, "message": "Webhook updated"})


@app.route('/api/webhooks/<int:index>', methods=['DELETE'])
def remove_webhook(index):
    """Remove a webhook"""
    webhooks = config.get("webhooks", [])
    
    if index < 0 or index >= len(webhooks):
        return jsonify({"success": False, "message": "Invalid webhook index"}), 400
    
    config["webhooks"].pop(index)
    save_config()
    
    return jsonify({"success": True, "message": "Webhook removed"})


@app.route('/api/webhooks/<int:index>/test', methods=['POST'])
def test_specific_webhook(index):
    """Test a specific webhook"""
    webhooks = config.get("webhooks", [])
    
    if index < 0 or index >= len(webhooks):
        return jsonify({"success": False, "message": "Invalid webhook index"}), 400
    
    webhook = webhooks[index]
    webhook_url = webhook.get("url", "")
    webhook_name = webhook.get("name", "Webhook")
    
    payload = {
        "username": "Paimon",
        "avatar_url": "https://fastcdn.hoyoverse.com/static-resource-v2/2023/11/08/9db76fb146f82c045bc276956f86e047_6878380451593228482.png",
        "embeds": [{
            "title": f"🔔 Test Notification",
            "description": f"Webhook **{webhook_name}** is configured correctly!",
            "color": 0x2ECC71,
            "timestamp": datetime.now(tzutc()).isoformat()
        }]
    }
    
    try:
        response = post_discord_webhook(webhook_url, payload)
        if response.status_code in [200, 204]:
            return jsonify({"success": True, "message": "Test notification sent"})
        else:
            return jsonify({"success": False, "message": f"Webhook returned {response.status_code}"})
    except Exception as e:
        return jsonify({"success": False, "message": "Invalid Discord URL or delivery failed"})


def get_support_payload():
    """Get the support notification payload"""
    return {
        "username": "HoYoLab Code Notifier",
        "avatar_url": "https://fastcdn.hoyoverse.com/static-resource-v2/2023/11/08/9db76fb146f82c045bc276956f86e047_6878380451593228482.png",
        "embeds": [{
            "title": "💝 Support HoYoLab Code Notifier",
            "description": (
                "Hey Travelers! 👋\n\n"
                "Enjoying automatic code notifications? This project is **free & open source**, "
                "crafted with love by **TheInfamousToTo**!\n\n"
                "If it's saved you from missing codes, consider giving back:"
            ),
            "color": 0x7C83FF,  # Purple/accent color matching the app
            "fields": [
                {
                    "name": "⭐ Star the Project",
                    "value": "[GitHub Repository](https://github.com/TheInfamousToTo/hoyolab-code-notifier)",
                    "inline": True
                },
                {
                    "name": "💖 Sponsor",
                    "value": "[GitHub Sponsors](https://github.com/sponsors/TheInfamousToTo)",
                    "inline": True
                },
                {
                    "name": "☕ Buy Me a Coffee",
                    "value": "[buymeacoffee.com](https://www.buymeacoffee.com/theinfamoustoto)",
                    "inline": True
                },
                {
                    "name": "❤️ Ko-fi",
                    "value": "[ko-fi.com](https://ko-fi.com/theinfamoustoto)",
                    "inline": True
                },
                {
                    "name": "💳 PayPal",
                    "value": "[paypal.me](https://paypal.me/alsatrawi)",
                    "inline": True
                },
                {
                    "name": "🎮 In-Game Support",
                    "value": "Genshin UID: `707631903`\n*(Genesis Crystals welcome!)*",
                    "inline": True
                }
            ],
            "thumbnail": {
                "url": "https://fastcdn.hoyoverse.com/static-resource-v2/2023/11/08/9db76fb146f82c045bc276956f86e047_6878380451593228482.png"
            },
            "footer": {
                "text": "Every bit helps keep this project alive! Thank you! 🙏",
                "icon_url": "https://github.githubassets.com/favicons/favicon.png"
            },
            "timestamp": datetime.now(tzutc()).isoformat()
        }]
    }


@app.route('/api/webhooks/<int:index>/support', methods=['POST'])
def send_support_to_webhook(index):
    """Send support notification to a specific webhook"""
    webhooks = config.get("webhooks", [])
    
    if index < 0 or index >= len(webhooks):
        return jsonify({"success": False, "message": "Invalid webhook index"}), 400
    
    webhook = webhooks[index]
    webhook_url = webhook.get("url", "")
    webhook_name = webhook.get("name", "Webhook")
    
    if not webhook_url:
        return jsonify({"success": False, "message": "Webhook URL is empty"})
    
    payload = get_support_payload()
    
    try:
        response = post_discord_webhook(webhook_url, payload)
        if response.status_code in [200, 204]:
            return jsonify({"success": True, "message": f"Support notification sent to {webhook_name}"})
        else:
            return jsonify({"success": False, "message": f"Webhook returned {response.status_code}"})
    except Exception as e:
        return jsonify({"success": False, "message": "Invalid Discord URL or delivery failed"})


@app.route('/api/send-support-notification', methods=['POST'])
def send_support_notification():
    """Send a support/donation reminder notification to all webhooks"""
    webhooks = config.get("webhooks", [])
    webhook_urls = [w.get("url") for w in webhooks if w.get("url")]
    
    if not webhook_urls:
        return jsonify({"success": False, "message": "No webhooks configured"})
    
    payload = get_support_payload()
    
    success_count = 0
    errors = []
    
    for url in webhook_urls:
        try:
            response = post_discord_webhook(url, payload)
            if response.status_code in [200, 204]:
                success_count += 1
            else:
                errors.append(f"Webhook returned {response.status_code}")
        except Exception as e:
            errors.append("Invalid Discord URL or delivery failed")
    
    if success_count > 0:
        msg = f"Support notification sent to {success_count} webhook(s)"
        if errors:
            msg += f" ({len(errors)} failed)"
        return jsonify({"success": True, "message": msg})
    else:
        return jsonify({"success": False, "message": f"All webhooks failed: {', '.join(errors[:3])}"})


@app.route('/api/clear-codes', methods=['POST'])
def clear_codes():
    """Clear sent codes history"""
    global sent_codes, code_expiration_data
    
    global code_seen_at, delivered_by_webhook
    data = request.get_json(silent=True) or {}
    if not isinstance(data, dict):
        return json_error("Expected a JSON object")
    game = data.get("game")
    if game and game not in GAMES_DATA:
        return json_error("Unknown game")
    
    if game and game in sent_codes:
        sent_codes[game] = []
        code_expiration_data[game] = {}
        code_seen_at.pop(game, None)
        delivered_by_webhook = {key: values for key, values in delivered_by_webhook.items() if not key.startswith(game + ":")}
    else:
        sent_codes = {k: [] for k in GAMES_DATA}
        code_expiration_data = {k: {} for k in GAMES_DATA}
        code_seen_at = {}
        delivered_by_webhook = {}
    save_sent_codes()
    return jsonify({"success": True, "message": "Codes cleared"})


# Initialize on module load (for gunicorn)
print("Starting HoYoLab Code Notifier...")
load_config()
load_sent_codes()
start_checker()

if __name__ == '__main__':
    # Run Flask development server (only when running directly)
    port = int(os.environ.get('PORT', 5000))
    # Keep direct Python execution private; Docker uses Gunicorn's separate bind.
    app.run(host=os.environ.get('DEV_HOST', '127.0.0.1'), port=port, debug=False)
