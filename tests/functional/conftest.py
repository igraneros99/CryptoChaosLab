import os
import tempfile
import jwt
import pytest

tmp_dir = tempfile.mkdtemp(prefix="ledger-test-")
os.environ["DATABASE_URL"] = f"sqlite:///{tmp_dir}/test.db"
os.environ["JWT_SECRET"] = "test-secret"

from fastapi.testclient import TestClient

import app.main as main_module

SECRET = "test-secret"


def token_for(sub, secret=SECRET):
    return jwt.encode({"sub": sub}, secret, algorithm="HS256")


@pytest.fixture()
def client():
    main_module.Base.metadata.create_all(main_module.engine)
    with TestClient(main_module.app) as c:
        yield c
