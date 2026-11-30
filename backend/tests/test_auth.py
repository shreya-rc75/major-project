import pyotp
from conftest import PASSWORD, login, make_user, totp_now

from app.models import Role


def test_health(client):
    assert client.get("/health").json()["status"] == "ok"
    assert client.get("/ready").json() == {"database": "ok", "model": "missing"}


def test_security_headers(client):
    r = client.get("/health")
    assert r.headers["X-Content-Type-Options"] == "nosniff"
    assert r.headers["X-Frame-Options"] == "DENY"


def test_login_success_and_me(client):
    make_user(Role.CLINICIAN, "doc@example.com")
    r = client.post("/api/auth/login", json={"email": "DOC@example.com", "password": PASSWORD})
    assert r.status_code == 200
    body = r.json()
    assert body["user"]["role"] == "clinician"
    assert "refresh_token" in r.cookies
    me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {body['access_token']}"})
    assert me.json()["email"] == "doc@example.com"


def test_login_wrong_password_gives_structured_error(client):
    make_user(Role.CLINICIAN, "doc@example.com")
    r = client.post("/api/auth/login", json={"email": "doc@example.com", "password": "wrong"})
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "unauthorized"


def test_no_hardcoded_otp(client):
    secret = pyotp.random_base32()
    make_user(Role.CLINICIAN, "doc@example.com", totp_secret=secret)
    r = client.post("/api/auth/login", json={"email": "doc@example.com", "password": PASSWORD})
    body = r.json()
    assert body["requires_2fa"] is True and "access_token" not in body and "otp" not in body
    bad = client.post("/api/auth/2fa/verify", json={"temp_token": body["temp_token"], "code": "123456"})
    if totp_now(secret) != "123456":
        assert bad.status_code == 401


def test_2fa_full_flow(client):
    make_user(Role.CLINICIAN, "doc@example.com")
    h = login(client, "doc@example.com")
    setup = client.post("/api/auth/2fa/setup", headers=h).json()
    assert setup["otpauth_uri"].startswith("otpauth://totp/") and setup["qr_png_base64"]
    secret = pyotp.parse_uri(setup["otpauth_uri"]).secret
    assert client.post("/api/auth/2fa/enable", headers=h, json={"code": "000000"}).status_code == 400
    assert client.post("/api/auth/2fa/enable", headers=h, json={"code": totp_now(secret)}).status_code == 200

    challenge = client.post("/api/auth/login", json={"email": "doc@example.com", "password": PASSWORD}).json()
    assert challenge["requires_2fa"]
    ok = client.post("/api/auth/2fa/verify", json={"temp_token": challenge["temp_token"], "code": totp_now(secret)})
    assert ok.status_code == 200 and ok.json()["access_token"]


def test_temp_2fa_token_cannot_be_used_as_access_token(client):
    make_user(Role.CLINICIAN, "doc@example.com", totp_secret=pyotp.random_base32())
    temp = client.post("/api/auth/login", json={"email": "doc@example.com", "password": PASSWORD}).json()["temp_token"]
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {temp}"}).status_code == 401


def test_refresh_rotation_and_reuse_detection(client):
    make_user(Role.CLINICIAN, "doc@example.com")
    client.post("/api/auth/login", json={"email": "doc@example.com", "password": PASSWORD})
    old = client.cookies.get("refresh_token")
    r1 = client.post("/api/auth/refresh")
    assert r1.status_code == 200
    new = client.cookies.get("refresh_token")
    assert new and new != old
    # Re-using the old (rotated) token revokes everything
    client.cookies.set("refresh_token", old, path="/api/auth")
    assert client.post("/api/auth/refresh").status_code == 401
    client.cookies.set("refresh_token", new, path="/api/auth")
    assert client.post("/api/auth/refresh").status_code == 401


def test_logout_revokes_refresh(client):
    make_user(Role.CLINICIAN, "doc@example.com")
    client.post("/api/auth/login", json={"email": "doc@example.com", "password": PASSWORD})
    token = client.cookies.get("refresh_token")
    assert client.post("/api/auth/logout").status_code == 200
    client.cookies.set("refresh_token", token, path="/api/auth")
    assert client.post("/api/auth/refresh").status_code == 401


def test_password_reset_flow(client, caplog):
    make_user(Role.CLINICIAN, "doc@example.com")
    caplog.set_level("WARNING")
    r = client.post("/api/auth/password-reset/request", json={"email": "doc@example.com"})
    assert r.status_code == 200
    unknown = client.post("/api/auth/password-reset/request", json={"email": "nobody@example.com"})
    assert unknown.json() == r.json()  # no account enumeration
    token = caplog.text.split("token=")[1].split()[0]
    assert client.post("/api/auth/password-reset/confirm",
                       json={"token": token, "new_password": "NewPassw0rd"}).status_code == 200
    # token is single-use (password fingerprint changed)
    assert client.post("/api/auth/password-reset/confirm",
                       json={"token": token, "new_password": "Another1pass"}).status_code == 400
    assert client.post("/api/auth/login", json={"email": "doc@example.com", "password": "NewPassw0rd"}).status_code == 200


def test_rate_limit_on_login(client, monkeypatch):
    from app.core.ratelimit import limiter
    make_user(Role.CLINICIAN, "doc@example.com")
    codes = []
    # The limit is configured high for tests; temporarily apply a strict one.
    limiter._default_limits = []
    from limits import parse
    route = "app.api.auth.login"
    original = limiter._route_limits[route]
    try:
        limiter._route_limits[route] = [type(original[0])(parse("3/minute"), original[0].key_func, None, False,
                                                         None, None, None, 1, False)]
        for _ in range(5):
            codes.append(client.post("/api/auth/login", json={"email": "doc@example.com", "password": "x"}).status_code)
    finally:
        limiter._route_limits[route] = original
    assert codes[:3] == [401, 401, 401] and 429 in codes[3:]


def test_weak_password_rejected(client, headers):
    r = client.post("/api/auth/register", headers=headers["admin"],
                    json={"email": "n@example.com", "full_name": "N", "password": "short", "role": "viewer"})
    assert r.status_code == 422


def test_serves_built_frontend_when_configured(tmp_path, monkeypatch):
    """With FRONTEND_DIST set, one process serves the website and the API (Colab demo)."""
    import importlib

    from fastapi.testclient import TestClient

    from app.core.config import settings
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<html>NextCervical app</html>")
    (dist / "assets" / "app.js").write_text("console.log(1)")
    monkeypatch.setattr(settings, "FRONTEND_DIST", dist)
    import app.main as main_module
    fresh = importlib.reload(main_module)
    try:
        with TestClient(fresh.app) as c:
            assert "NextCervical" in c.get("/").text
            assert "NextCervical" in c.get("/patients/12").text  # SPA deep link
            assert c.get("/assets/app.js").text == "console.log(1)"
            assert c.get("/health").json()["status"] == "ok"
            assert c.get("/api/does-not-exist").status_code == 404
            assert c.get("/../../etc/passwd").status_code in (200, 404)  # never escapes dist
            assert "root:" not in c.get("/..%2F..%2Fetc%2Fpasswd").text
    finally:
        monkeypatch.setattr(settings, "FRONTEND_DIST", None)
        importlib.reload(main_module)
