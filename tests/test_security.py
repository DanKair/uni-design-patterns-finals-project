"""IP blacklist, brute-force auto-ban, rate limiting, proxy-aware IPs, security headers."""
from core.config import settings
from tests.conftest import bearer


def test_brute_force_login_auto_bans_ip(client, api_user):
    for _ in range(settings.MAX_FAILED_LOGINS):
        client.post("/api/auth/login", data={"username": api_user[0], "password": "wrong-pass-1"})

    # The IP is now banned for EVERYTHING — even the correct password and public pages
    r = client.post("/api/auth/login", data={"username": api_user[0], "password": api_user[1]})
    assert r.status_code == 403
    assert client.get("/api/products").status_code == 403
    assert client.get("/").status_code == 403


def test_successful_login_resets_failure_counter(client, api_user):
    for _ in range(settings.MAX_FAILED_LOGINS - 1):
        client.post("/api/auth/login", data={"username": api_user[0], "password": "wrong-pass-1"})
    client.post("/api/auth/login", data={"username": api_user[0], "password": api_user[1]})
    client.post("/api/auth/login", data={"username": api_user[0], "password": "wrong-pass-1"})
    assert client.get("/api/products").status_code == 200   # not banned


def test_admin_can_block_and_unblock_ip(client, admin_tokens):
    h = bearer(admin_tokens["access_token"])
    assert client.post("/api/admin/blocked-ips", headers=h, json={"ip": "203.0.113.7", "hours": 2}).status_code == 201
    listed = client.get("/api/admin/blocked-ips", headers=h).json()
    assert listed[0]["ip"] == "203.0.113.7" and 0 < listed[0]["expires_in_seconds"] <= 7200
    assert client.delete("/api/admin/blocked-ips/203.0.113.7", headers=h).status_code == 200
    assert client.get("/api/admin/blocked-ips", headers=h).json() == []


def test_admin_cannot_block_own_ip_or_garbage(client, admin_tokens):
    h = bearer(admin_tokens["access_token"])
    assert client.post("/api/admin/blocked-ips", headers=h, json={"ip": "testclient"}).status_code == 422
    assert client.post("/api/admin/blocked-ips", headers=h, json={"ip": "1.2.3"}).status_code == 422


def test_customer_cannot_use_admin_api(client, api_user):
    r = client.get("/api/admin/blocked-ips", headers=bearer(api_user[2]["access_token"]))
    assert r.status_code == 403


def test_rate_limit_returns_429_with_retry_after(client, monkeypatch):
    monkeypatch.setattr(settings, "RATE_LIMIT_PER_MINUTE", 5)
    codes = [client.get("/api/categories").status_code for _ in range(7)]
    assert codes[:5] == [200] * 5 and codes[-1] == 429
    r = client.get("/api/categories")
    assert int(r.headers["Retry-After"]) > 0


def test_spoofed_x_forwarded_for_is_ignored_without_trusted_proxy(client):
    r = client.get("/api/admin/my-ip", headers={"X-Forwarded-For": "1.1.1.1"})
    assert r.json()["ip_address"] == "testclient"


def test_x_forwarded_for_is_used_behind_trusted_proxy(client, monkeypatch):
    monkeypatch.setattr(settings, "TRUSTED_PROXIES", "testclient")
    r = client.get("/api/admin/my-ip", headers={"X-Forwarded-For": "8.8.8.8"})
    assert r.json()["ip_address"] == "8.8.8.8"


def test_security_headers_and_request_id(client):
    r = client.get("/")
    assert r.headers["X-Frame-Options"] == "DENY"
    assert r.headers["X-Content-Type-Options"] == "nosniff"
    assert len(r.headers["X-Request-ID"]) >= 8


def test_audit_log_records_security_events(client, api_user, admin_tokens):
    client.post("/api/auth/login", data={"username": api_user[0], "password": "wrong-pass-1"})
    events = [e["event"] for e in client.get("/api/admin/audit-log", headers=bearer(admin_tokens["access_token"])).json()]
    assert "auth.login_failed" in events and "auth.login" in events
