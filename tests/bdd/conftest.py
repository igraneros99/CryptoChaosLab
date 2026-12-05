import os
import tempfile

import pytest

tmp_dir = tempfile.mkdtemp(prefix="ledger-bdd-")
os.environ["DATABASE_URL"] = f"sqlite:///{tmp_dir}/bdd.db"
os.environ["JWT_SECRET"] = "test-secret"

import app.main as main_module
from fastapi.testclient import TestClient

SECRET = "test-secret"


@pytest.fixture()
def client():
    main_module.Base.metadata.create_all(main_module.engine)
    with TestClient(main_module.app) as c:
        yield c


@pytest.fixture()
def browser():
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = p.chromium.launch()
        yield b
        b.close()


@pytest.fixture()
def page(browser):
    ctx = browser.new_context()
    pg = ctx.new_page()
    yield pg
    ctx.close()


def tok(sub, secret=SECRET):
    import jwt, time
    return jwt.encode({"sub": sub}, secret, algorithm="HS256")
