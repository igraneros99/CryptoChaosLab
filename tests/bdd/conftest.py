import os
import tempfile

import pytest

tmp_dir = tempfile.mkdtemp(prefix="ledger-bdd-")
os.environ["DATABASE_URL"] = f"sqlite:///{tmp_dir}/bdd.db"
os.environ["JWT_SECRET"] = "test-secret"

from fastapi.testclient import TestClient

import app.main as main_module

SECRET = "test-secret"


@pytest.fixture()
def client():
    os.environ["JWT_SECRET"] = "test-secret"
    main_module.rebind_engine(os.environ["DATABASE_URL"])
    import app.worker as worker_mod
    worker_mod.rebind_engine(os.environ["DATABASE_URL"])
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


def tok(sub, secret=SECRET, tenant_id="default"):

    import jwt
    return jwt.encode({"sub": sub, "tenant_id": tenant_id}, secret, algorithm="HS256")

# Collect .feature files by importing the steps module that binds them
from pathlib import Path as _Path

import pytest as _pytest
from _pytest.nodes import Collector as _NodeCollector

_steps_dir = _Path(__file__).resolve().parent / "steps"


class FeatureModule(_NodeCollector):
    """Collector for a .feature file; yields the steps-module's tests."""

    def __init__(self, parent, path):
        super().__init__(name=path.name, parent=parent, path=path)

    @classmethod
    def from_parent(cls, parent, path):
        return super().from_parent(parent=parent, path=path)

    def collect(self):
        for p in sorted(_steps_dir.glob("*_steps.py")):
            if self.path.name in p.read_text():
                yield _pytest.Module.from_parent(self, path=p)
                return
        return []


def pytest_collect_file(file_path, parent):
    if file_path.suffix != ".feature":
        return None
    if not parent.session.isinitpath(file_path):
        return None
    return FeatureModule.from_parent(parent, path=file_path)

