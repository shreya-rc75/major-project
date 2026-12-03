"""Test fixtures: isolated SQLite DB + upload dir, users for every role."""

import io
import os
import tempfile

_tmp = tempfile.mkdtemp(prefix="nextcervical-test-")
os.environ.update(
    JWT_SECRET="test-secret-" + "x" * 40,
    DATABASE_URL=f"sqlite:///{_tmp}/test.db",
    UPLOAD_DIR=f"{_tmp}/uploads",
    MODEL_PATH=f"{_tmp}/no-model.pt",
    ENV="test",
    LOGIN_RATE_LIMIT="1000/minute",
)

import numpy as np  # noqa: E402
import pyotp  # noqa: E402
import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from PIL import Image as PILImage  # noqa: E402

from app.core.security import hash_password  # noqa: E402
from app.database import Base, SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Role, User  # noqa: E402

PASSWORD = "Passw0rd123"


@pytest.fixture(autouse=True)
def fresh_db():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    from app.core.ratelimit import limiter
    limiter.reset()
    yield


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


def make_user(role: Role, email: str | None = None, totp_secret: str | None = None) -> User:
    with SessionLocal() as db:
        user = User(
            email=email or f"{role.value}@example.com",
            full_name=f"Test {role.value.title()}",
            hashed_password=hash_password(PASSWORD),
            role=role,
            totp_secret=totp_secret,
            totp_enabled=bool(totp_secret),
        )
        db.add(user)
        db.commit()
        db.refresh(user)
        return user


def login(client, email: str) -> dict:
    r = client.post("/api/auth/login", json={"email": email, "password": PASSWORD})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture
def headers(client):
    """Auth headers for each role: headers['admin'], headers['clinician'], ..."""
    out = {}
    for role in Role:
        user = make_user(role)
        out[role.value] = login(client, user.email)
    return out


def image_bytes(fmt="PNG", size=(512, 512), pattern=True) -> bytes:
    rng = np.random.default_rng(0)
    if pattern:
        arr = rng.integers(0, 255, (size[1], size[0], 3), dtype=np.uint8)  # sharp, textured
    else:
        arr = np.full((size[1], size[0], 3), 128, dtype=np.uint8)  # flat = "blurry"
    buf = io.BytesIO()
    PILImage.fromarray(arr).save(buf, format=fmt)
    return buf.getvalue()


def totp_now(secret: str) -> str:
    return pyotp.TOTP(secret).now()
