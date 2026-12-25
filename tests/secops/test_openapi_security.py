"""OpenAPI security assertions for crypto-ledger-api.

Asserts the generated /openapi.json declares a bearer security scheme and that
protected routes require it, and that security headers middleware is wired.
"""
import os

import pytest
from fastapi.testclient import TestClient

os.environ["JWT_SECRET"] = "test-secret"

import app.main as main_module


@pytest.fixture(scope="module")
def client():
    # Reuse the shared TestingSessionLocal bound by other secops modules;
    # these assertions don't require DB-backed routes.
    with TestClient(main_module.app) as c:
        yield c


def test_openapi_declares_bearer_auth(client):
    spec = client.get("/openapi.json").json()
    schemes = spec.get("components", {}).get("securitySchemes", {})
    assert schemes, "OpenAPI spec must declare securitySchemes"
    bearer = [s for s in schemes.values() if s.get("type") == "http" and s.get("scheme") == "bearer"]
    assert bearer, "OpenAPI spec must declare an http bearer security scheme"
    assert "HTTPBearer" in schemes, "expected the HTTPBearer scheme used by /v1/ operations"


def test_protected_paths_require_security(client):
    spec = client.get("/openapi.json").json()
    protected = [p for p in spec.get("paths", {}) if p.startswith("/v1/")]
    assert protected, "expected protected /v1/ paths in the spec"
    for path in protected:
        for method, op in spec["paths"][path].items():
            if isinstance(op, dict):
                assert op.get("security") == [{"HTTPBearer": []}], f"{path} {method} missing HTTPBearer security"


def test_protected_routes_return_401_without_token(client):
    for path in ("/v1/accounts/00000000-0000-0000-0000-000000000000",):
        r = client.get(path)
        assert r.status_code == 401, f"{path} should require bearer auth, got {r.status_code}"


def test_health_remains_public(client):
    assert client.get("/health/live").status_code == 200


def test_security_headers_present(client):
    r = client.get("/health/live")
    for h in ("x-content-type-options", "x-frame-options", "strict-transport-security"):
        assert h in {k.lower(): v for k, v in r.headers.items()}, f"missing header {h}"
