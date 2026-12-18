"""JWT lifecycle: issue -> use -> expire / blacklist / rotate / reuse-detect / revoke."""
from datetime import timedelta

import jwt as pyjwt

from core.config import settings
from core.security import create_access_token
from tests.conftest import bearer, login


def _claims(token: str) -> dict:
    return pyjwt.decode(token, settings.SECRET_KEY, algorithms=["HS256"], issuer=settings.JWT_ISSUER)


def test_access_token_lifetime_is_15_to_25_minutes(api_user):
    claims = _claims(api_user[2]["access_token"])
    assert 15 * 60 <= claims["exp"] - claims["iat"] <= 25 * 60
    assert claims["type"] == "access" and claims["jti"] and claims["sid"]


def test_protected_endpoint_requires_token(client):
    r = client.get("/api/auth/me")
    assert r.status_code == 401 and r.headers["WWW-Authenticate"].startswith("Bearer")


def test_valid_token_grants_access(client, api_user):
    email, _, tokens = api_user
    assert client.get("/api/auth/me", headers=bearer(tokens["access_token"])).json()["email"] == email


def test_expired_access_token_is_rejected(client, api_user):
    c = _claims(api_user[2]["access_token"])
    expired = create_access_token(user_id=int(c["sub"]), role="customer", token_version=c["ver"],
                                  session_id=c["sid"], expires_delta=timedelta(seconds=-5))
    r = client.get("/api/auth/me", headers=bearer(expired.token))
    assert r.status_code == 401 and r.json()["reason"] == "expired"


def test_tampered_token_is_rejected(client, api_user):
    payload = pyjwt.decode(api_user[2]["access_token"], options={"verify_signature": False})
    forged = pyjwt.encode({**payload, "role": "admin"}, "attacker-key-" + "y" * 40, algorithm="HS256")
    assert client.get("/api/auth/me", headers=bearer(forged)).status_code == 401


def test_alg_none_token_is_rejected(client, api_user):
    payload = pyjwt.decode(api_user[2]["access_token"], options={"verify_signature": False})
    unsigned = pyjwt.encode(payload, key=None, algorithm="none")
    assert client.get("/api/auth/me", headers=bearer(unsigned)).status_code == 401


def test_logout_blacklists_access_token_in_redis(client, api_user):
    tokens = api_user[2]
    r = client.post("/api/auth/logout", headers=bearer(tokens["access_token"]),
                    json={"refresh_token": tokens["refresh_token"]})
    assert r.status_code == 204
    # The token is NOT expired yet, but it is on the Redis blacklist:
    r = client.get("/api/auth/me", headers=bearer(tokens["access_token"]))
    assert r.status_code == 401 and r.json()["reason"] == "revoked"
    assert client.post("/api/auth/refresh", json={"refresh_token": tokens["refresh_token"]}).status_code == 401


def test_refresh_rotates_tokens(client, api_user):
    old = api_user[2]
    new = client.post("/api/auth/refresh", json={"refresh_token": old["refresh_token"]}).json()
    assert new["refresh_token"] != old["refresh_token"]
    assert client.get("/api/auth/me", headers=bearer(new["access_token"])).status_code == 200


def test_refresh_token_reuse_revokes_the_whole_family(client, api_user):
    old = api_user[2]
    new = client.post("/api/auth/refresh", json={"refresh_token": old["refresh_token"]}).json()

    # Attacker replays the OLD (already rotated) refresh token:
    r = client.post("/api/auth/refresh", json={"refresh_token": old["refresh_token"]})
    assert r.status_code == 401 and r.json()["reason"] == "reuse"

    # ...so even the legitimate NEW tokens are dead now
    assert client.get("/api/auth/me", headers=bearer(new["access_token"])).status_code == 401
    assert client.post("/api/auth/refresh", json={"refresh_token": new["refresh_token"]}).status_code == 401


def test_logout_everywhere(client, api_user):
    email, password, device_a = api_user
    device_b = login(client, email, password)
    assert client.post("/api/auth/logout-all", headers=bearer(device_a["access_token"])).status_code == 204
    for d in (device_a, device_b):
        assert client.get("/api/auth/me", headers=bearer(d["access_token"])).status_code == 401
        assert client.post("/api/auth/refresh", json={"refresh_token": d["refresh_token"]}).status_code == 401


def test_revoking_one_session_kills_only_that_device_immediately(client, api_user):
    email, password, laptop = api_user
    phone = login(client, email, password)
    sessions = client.get("/api/auth/sessions", headers=bearer(laptop["access_token"])).json()
    phone_sid = _claims(phone["access_token"])["sid"]
    assert {s["jti"] for s in sessions} >= {phone_sid}

    r = client.delete(f"/api/auth/sessions/{phone_sid}", headers=bearer(laptop["access_token"]))
    assert r.status_code == 204
    assert client.get("/api/auth/me", headers=bearer(phone["access_token"])).status_code == 401
    assert client.get("/api/auth/me", headers=bearer(laptop["access_token"])).status_code == 200


def test_change_password_signs_out_other_devices(client, api_user):
    email, password, device_a = api_user
    device_b = login(client, email, password)
    r = client.post("/api/auth/change-password", headers=bearer(device_a["access_token"]), json={
        "current_password": password, "new_password": "NewPassw0rd9", "password_confirm": "NewPassw0rd9"})
    assert r.status_code == 200
    assert client.get("/api/auth/me", headers=bearer(device_b["access_token"])).status_code == 401
    assert client.get("/api/auth/me", headers=bearer(r.json()["access_token"])).status_code == 200


def test_wrong_password_and_unknown_email_look_identical(client, api_user):
    wrong = client.post("/api/auth/login", data={"username": api_user[0], "password": "nope12345"})
    unknown = client.post("/api/auth/login", data={"username": "ghost@test.kz", "password": "nope12345"})
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json()["detail"] == unknown.json()["detail"]


def test_registration_validation(client, api_user):
    dup = client.post("/api/auth/register", json={"email": api_user[0], "full_name": "X Y",
                                                  "password": "Passw0rd123", "password_confirm": "Passw0rd123"})
    weak = client.post("/api/auth/register", json={"email": "weak@test.kz", "full_name": "W W",
                                                   "password": "aaaaaaaa", "password_confirm": "aaaaaaaa"})
    assert dup.status_code == 409 and weak.status_code == 422


def test_browser_cookies_are_httponly_and_scoped(client, api_user):
    email, password, _ = api_user
    r = client.post("/auth/login", data={"email": email, "password": password, "next": "/cart"},
                    follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/cart"
    cookies = ",".join(r.headers.get_list("set-cookie"))
    assert "HttpOnly" in cookies and "samesite=lax" in cookies.lower() and "Path=/auth" in cookies

    assert client.get("/cart", follow_redirects=False).status_code == 200
    client.post("/auth/logout", follow_redirects=False)
    assert client.get("/cart", follow_redirects=False).status_code == 303


def test_open_redirect_is_blocked(client, api_user):
    email, password, _ = api_user
    r = client.post("/auth/login", data={"email": email, "password": password, "next": "https://evil.com"},
                    follow_redirects=False)
    assert r.headers["location"] == "/"
