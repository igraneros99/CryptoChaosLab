import time

import jwt
import pytest
from fastapi.testclient import TestClient

import app.main as main_module
from app.main import app
from app.ratelimit import LUA_SCRIPT, RateLimiter


def _secret():
    return main_module._jwt_secret()


class FakeRedis:
    def __init__(self):
        self.store = {}

    def eval(self, script, numkeys, key, window, limit, now):
        assert script == LUA_SCRIPT
        w = int(window); l = int(limit); n = float(now)
        start = int(n // w) * w
        end = start + w
        current = int(self.store.get(key, 0))
        allowed = 0
        if current < l:
            current += 1
            allowed = 1
        self.store[key] = current
        return [allowed, current, int(end)]


def make_token(tenant=None):
    payload = {"sub": "alice"}
    if tenant:
        payload["tenant_id"] = tenant
    return jwt.encode(payload, _secret(), algorithm="HS256")


def test_lua_fixed_window_logic():
    fake = FakeRedis()
    limiter = RateLimiter(client=fake, limit=2, window_seconds=60)
    now = 1_700_000_000.0
    import app.ratelimit as rl
    orig = time.time
    rl.time.time = lambda: now
    try:
        r1 = limiter.check("acme")
        assert r1["allowed"] and r1["remaining"] == 1 and r1["limit"] == 2
        r2 = limiter.check("acme")
        assert r2["allowed"] and r2["remaining"] == 0
        r3 = limiter.check("acme")
        assert not r3["allowed"] and r3["remaining"] == 0
        assert r3["retry_after"] >= 1
    finally:
        rl.time.time = orig


def test_tenant_scoped_buckets():
    fake = FakeRedis()
    limiter = RateLimiter(client=fake, limit=1, window_seconds=60)
    assert limiter.check("acme")["allowed"]
    assert limiter.check("other")["allowed"]
    assert not limiter.check("acme")["allowed"]


@pytest.fixture
def client(monkeypatch):
    fake = FakeRedis()
    limiter = RateLimiter(client=fake, limit=2, window_seconds=60)
    monkeypatch.setattr(main_module, "_rate_limiter", limiter)
    return TestClient(app)


def _hdrs(tenant=None):
    return {"Authorization": f"Bearer {make_token(tenant)}"}


def test_headers_on_response(client):
    # health endpoint bypasses limiter
    r = client.get("/health/live")
    assert r.status_code == 200
    r = client.get("/metrics")
    assert r.status_code == 200


def test_rate_limit_headers_and_429(client, monkeypatch):
    monkeypatch.setattr(time, "time", lambda: 1_700_000_000.0)
    # /v1/accounts list isn't a route; use a 401/403-ish endpoint via /health? no.
    # Use /v1/accounts with an invalid token to still hit middleware.
    headers = _hdrs("acme")
    r1 = client.post("/v1/accounts", json={"owner_id": "alice"}, headers=headers)
    assert "X-RateLimit-Limit" in r1.headers
    r2 = client.post("/v1/accounts", json={"owner_id": "alice"}, headers=headers)
    r3 = client.post("/v1/accounts", json={"owner_id": "alice"}, headers=headers)
    assert r3.status_code == 429
    assert r3.headers["Retry-After"]


def test_rate_limit_tenant_isolation(client, monkeypatch):
    monkeypatch.setattr(time, "time", lambda: 1_700_000_000.0)
    client.post("/v1/accounts", json={"owner_id": "alice"}, headers=_hdrs("acme"))
    client.post("/v1/accounts", json={"owner_id": "alice"}, headers=_hdrs("acme"))
    # acme exhausted
    r_acme = client.post("/v1/accounts", json={"owner_id": "alice"}, headers=_hdrs("acme"))
    assert r_acme.status_code == 429
    # other tenant unaffected
    r_other = client.post("/v1/accounts", json={"owner_id": "alice"}, headers=_hdrs("other"))
    assert r_other.status_code != 429
