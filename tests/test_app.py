"""Regression tests for access control, configuration and webhook delivery."""
import base64
import hashlib
import hmac
import importlib
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

# Setup must happen before importing app: Gunicorn-style startup loads state.
TEST_DIR = tempfile.TemporaryDirectory()
os.environ["CONFIG_PATH"] = str(Path(TEST_DIR.name) / "config.json")
os.environ["CODES_PATH"] = str(Path(TEST_DIR.name) / "sent_codes.json")
os.environ["ADMIN_TOKEN"] = "test-token-with-at-least-32-characters"
os.environ["STATS_SERVICE_URL"] = ""  # never post to the real stats service
notifier = importlib.import_module("app")
notifier_security = importlib.import_module("security")
notifier.stop_checker.set()
CSRF = hmac.digest(
    os.environ["ADMIN_TOKEN"].encode(),
    b"hoyolab-code-notifier-csrf-v1", "sha256"
).hex()
AUTH = "Basic " + base64.b64encode(
    ("admin:" + os.environ["ADMIN_TOKEN"]).encode()
).decode()
VALID_URL = "https://discord.com/api/webhooks/123456789/token_abc-123.DEF"


class DashboardSecurityTests(unittest.TestCase):
    def setUp(self):
        self.client = notifier.app.test_client()
        notifier.config["webhooks"] = []
        self.headers = {"Authorization": AUTH, "X-CSRF-Token": CSRF}
        self.read_headers = {"Authorization": AUTH}

    def test_healthcheck_is_public_and_non_sensitive(self):
        self.assertEqual(self.client.get("/health").status_code, 200)
        self.assertEqual(self.client.get("/health").json, {"status": "ok"})

    def test_read_and_html_require_authentication(self):
        page = self.client.get("/")
        self.assertEqual(page.status_code, 302)
        self.assertTrue(page.location.endswith("/login"))
        api = self.client.get("/api/config")
        self.assertEqual(api.status_code, 401)
        self.assertNotIn("WWW-Authenticate", api.headers)  # no browser pop-up
        self.assertEqual(self.client.get("/", headers=self.read_headers).status_code, 200)

    def test_login_page_signs_in_and_out(self):
        client = notifier.app.test_client()
        self.assertEqual(client.get("/login").status_code, 200)
        with patch.object(notifier_security.time, "sleep"):
            bad = client.post("/login", data={"username": "admin", "password": "wrong"})
        self.assertEqual(bad.status_code, 401)
        self.assertEqual(client.get("/api/config").status_code, 401)
        good = client.post("/login", data={"username": "admin", "password": os.environ["ADMIN_TOKEN"]})
        self.assertEqual(good.status_code, 302)
        self.assertEqual(client.get("/api/config").status_code, 200)
        self.assertEqual(client.post("/logout").status_code, 403)  # CSRF still required
        self.assertEqual(client.post("/logout", data={"csrf_token": CSRF}).status_code, 302)
        self.assertEqual(client.get("/api/config").status_code, 401)

    def test_csrf_required_for_mutations(self):
        result = self.client.post("/api/config", json={"check_interval": 900},
                                  headers=self.read_headers)
        self.assertEqual(result.status_code, 403)

    def test_config_validation_is_atomic(self):
        previous = notifier.config["check_interval"]
        result = self.client.post(
            "/api/config", json={"check_interval": "not-a-number"},
            headers=self.headers
        )
        self.assertEqual(result.status_code, 400)
        self.assertEqual(notifier.config["check_interval"], previous)

    def test_invalid_timezone_returns_400(self):
        result = self.client.post(
            "/api/config", json={"timezone": "Unreal/Nowhere"}, headers=self.headers
        )
        self.assertEqual(result.status_code, 400)

    def test_invalid_discord_targets_rejected(self):
        invalid = [
            "http://discord.com/api/webhooks/1/token",
            "https://127.0.0.1/internal",
            "https://discord.com.evil.invalid/api/webhooks/1/token",
            "https://discord.com@evil.invalid/api/webhooks/1/token",
            "https://discord.com:8443/api/webhooks/1/token",
            "https://discord.com/api/webhooks/1/token?x=1",
        ]
        for target in invalid:
            with self.subTest(target=target):
                result = self.client.post(
                    "/api/webhooks",
                    json={"name": "example", "url": target,
                          "games": {"genshin": True}},
                    headers=self.headers
                )
                self.assertEqual(result.status_code, 400)

    def test_valid_webhook_and_duplicate_refused(self):
        data = {"name": "<img src=x onerror=alert(1)>",
                "url": VALID_URL, "games": {"genshin": True}}
        response = self.client.post("/api/webhooks", json=data, headers=self.headers)
        self.assertEqual(response.status_code, 200)
        response = self.client.post("/api/webhooks", json=data, headers=self.headers)
        self.assertEqual(response.status_code, 400)

    def test_unvalidated_test_url_cannot_be_used_for_ssrf(self):
        response = self.client.post("/api/test-webhook",
                                    json={"webhook_url": "http://127.0.0.1:8000"},
                                    headers=self.headers)
        self.assertFalse(response.json["success"])

    def test_local_statistics(self):
        result = self.client.get("/api/dashboard-summary", headers=self.read_headers)
        self.assertEqual(result.status_code, 200)
        self.assertIn("total_codes", result.json)
        self.assertEqual(len(self.client.get("/api/statistics/frequency?days=5",
                               headers=self.read_headers).json["daily"]), 5)

    def test_community_stats_report_and_proxy(self):
        self.assertEqual(self.client.get("/api/community", headers=self.read_headers).status_code, 404)
        url = "https://stats.example/api/webhook/code-discovered"
        with patch.object(notifier, "STATS_SERVICE_URL", url), \
                patch.object(notifier.requests, "post") as post, \
                patch.object(notifier.requests, "get") as get:
            notifier.report_to_stats_service("genshin", "ABC", "", None, 3)
            sent = post.call_args.kwargs["json"]
            self.assertRegex(sent["instance_id"], r"^[0-9a-f]{32}$")
            self.assertEqual(sent["instance_id"], notifier.instance_id())  # stable across calls
            self.assertEqual(sent["recipients"], 3)
            self.assertEqual(sent["channels"], 0)
            other = "https://discord.com/api/webhooks/123456789/second_token.abc"
            notifier.config["webhooks"] = [
                {"url": VALID_URL, "games": {"genshin": True, "planet": True}},
                {"url": other, "games": {"genshin": True}},
                {"url": "https://discord.com/api/webhooks/1/off", "games": {"genshin": False}},
            ]
            notifier.report_to_stats_service("planet", "ABC", "", None, 1)
            self.assertEqual(post.call_args.kwargs["json"]["channels"], 2)
            get.return_value = Mock(status_code=200, json=lambda: {"active_installs": 5})
            get.return_value.raise_for_status = Mock()
            notifier._community_cache.update(at=0, data=None)
            result = self.client.get("/api/community", headers=self.read_headers)
            self.assertEqual(result.json, {"active_installs": 5})
            self.assertEqual(get.call_args.args[0], "https://stats.example/api/community")

    def test_retries_failed_webhooks_without_repeating_success(self):
        other = "https://discord.com/api/webhooks/123456789/second_token.abc"
        notifier.config["webhooks"] = [
            {"name": "primary", "url": VALID_URL, "games": {"genshin": True}},
            {"name": "backup", "url": other, "games": {"genshin": True}},
        ]
        notifier.delivered_by_webhook.clear()
        data = {"code": "HAPPYTEST", "rewards": []}
        with patch.object(notifier, "post_discord_webhook") as send, \
             patch.object(notifier.time, "sleep"):
            send.side_effect = [Mock(status_code=204), Mock(status_code=500),
                                Mock(status_code=204)]
            self.assertFalse(notifier.send_discord_notification("genshin", data))
            self.assertTrue(notifier.send_discord_notification("genshin", data))
            self.assertEqual(send.call_count, 3)
            self.assertEqual(send.call_args.args[0], other)

    def test_petit_planet_recipient_accepted(self):
        result = self.client.post("/api/webhooks", headers=self.headers, json={
            "name": "planet", "url": VALID_URL, "games": {"planet": True}})
        self.assertEqual(result.status_code, 200, result.json)
        self.assertTrue(notifier.config["webhooks"][0]["games"]["planet"])

    def test_recipient_stats_follow_delivery_log(self):
        other = "https://discord.com/api/webhooks/123456789/second_token.abc"
        notifier.config["webhooks"] = [
            {"name": "primary", "url": VALID_URL, "games": {"genshin": True, "zenless": True}},
            {"name": "backup", "url": other, "games": {"genshin": True}},
        ]
        digest = lambda url: hashlib.sha256(url.encode()).hexdigest()
        notifier.delivered_by_webhook.clear()
        notifier.delivered_by_webhook.update({
            "genshin:AAA": [digest(VALID_URL), digest(other)],
            "zenless:BBB": [digest(VALID_URL)],
        })
        notifier.code_seen_at.update({
            "genshin": {"AAA": "2026-12-01T10:00:00+00:00"},
            "zenless": {"BBB": "2026-12-03T10:00:00+00:00"},
        })
        stats = self.client.get("/api/status", headers=self.read_headers).json["recipients"]
        primary, backup = stats["items"]
        self.assertEqual(primary["total"], 2)
        self.assertEqual(primary["by_game"], {"genshin": 1, "zenless": 1})
        self.assertEqual(primary["last"], "2026-12-03T10:00:00+00:00")
        self.assertEqual(backup["total"], 1)
        self.assertEqual(stats["since"], "2026-12-01T10:00:00+00:00")


if __name__ == "__main__":
    unittest.main()
