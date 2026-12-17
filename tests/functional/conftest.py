import os
import tempfile

import pytest

from tests.helpers import make_jwt

tmp_dir = tempfile.mkdtemp(prefix="ledger-test-")
os.environ["DATABASE_URL"] = f"sqlite:///{tmp_dir}/test.db"
os.environ["JWT_SECRET"] = "test-secret"

from fastapi.testclient import TestClient

import app.main as main_module

SECRET = "test-secret"


def token_for(sub, secret=SECRET):
    return make_jwt(sub, secret=secret)


@pytest.fixture()
def client():
    os.environ["JWT_SECRET"] = "test-secret"
    main_module.rebind_engine(os.environ["DATABASE_URL"])
    import app.worker as worker_mod
    worker_mod.rebind_engine(os.environ["DATABASE_URL"])
    main_module.Base.metadata.create_all(main_module.engine)
    with TestClient(main_module.app) as c:
        yield c
