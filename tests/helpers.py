import os
import time
import urllib.request

import jwt

BASE_URL = os.getenv("API_BASE_URL", os.getenv("UI_BASE_URL", "http://127.0.0.1:8088"))
DEFAULT_SECRET = os.getenv("SECOPS_JWT_SECRET", "dev-only-secret-change-me-0123456789abcdef0123456789")


def stack_up() -> bool:
    try:
        with urllib.request.urlopen(f"{BASE_URL}/health/ready", timeout=3) as r:
            return r.status == 200
    except Exception:
        return False


def make_jwt(sub, secret=None, exp_offset=None, tenant_id="default"):
    payload = {"sub": sub, "tenant_id": tenant_id}
    if exp_offset is not None:
        payload["exp"] = int(time.time()) + exp_offset
    return jwt.encode(payload, secret or DEFAULT_SECRET, algorithm="HS256")
