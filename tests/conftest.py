import os
import sys
import tempfile
from pathlib import Path

import pytest

# Isolated database, in-memory Redis and a fixed secret BEFORE the app is imported
_tmp = tempfile.mkdtemp()
os.environ["DATABASE_URL"] = f"sqlite:///{_tmp}/test.db"
os.environ["REDIS_URL"] = ""
os.environ["SECRET_KEY"] = "test-secret-key-" + "x" * 48
os.environ["RATE_LIMIT_PER_MINUTE"] = "100000"
os.environ["AUTH_RATE_LIMIT_PER_MINUTE"] = "100000"

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)  # templates/ and static/ are relative paths

from fastapi.testclient import TestClient  # noqa: E402

from core.config import settings  # noqa: E402
from core.redis import counters_redis, ip_redis, token_blacklist  # noqa: E402
from main import app  # noqa: E402
from services.payments.providers import CardProcessorClient, KaspiPaySDK  # noqa: E402


@pytest.fixture(autouse=True)
def clean_redis():
    """Every test starts with empty blacklists / counters and healthy payment providers."""
    for store in (token_blacklist, ip_redis, counters_redis):
        store.flushdb()
    KaspiPaySDK.fail_next_calls = 0
    CardProcessorClient.fail_next_calls = 0
    yield


@pytest.fixture()
def client():
    with TestClient(app) as c:  # `with` runs the lifespan -> creates tables, seeds, wires events
        yield c


_counter = {"n": 0}


def bearer(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def login(client, email: str, password: str) -> dict:
    r = client.post("/api/auth/login", data={"username": email, "password": password})
    assert r.status_code == 200, r.text
    return r.json()


@pytest.fixture()
def api_user(client):
    """Registers a fresh customer. Returns (email, password, tokens)."""
    _counter["n"] += 1
    email, password = f"user{_counter['n']}@test.kz", "Passw0rd123"
    r = client.post("/api/auth/register", json={
        "email": email, "full_name": "Test User", "password": password, "password_confirm": password})
    assert r.status_code == 201, r.text
    return email, password, login(client, email, password)


@pytest.fixture()
def admin_tokens(client):
    return login(client, settings.ADMIN_EMAIL, settings.ADMIN_PASSWORD)


@pytest.fixture()
def manager_tokens(client):
    return login(client, settings.MANAGER_EMAIL, settings.MANAGER_PASSWORD)
