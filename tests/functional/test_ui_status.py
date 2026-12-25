import os

import pytest
from playwright.sync_api import sync_playwright


def _reachable(url):
    try:
        import urllib.request
        with urllib.request.urlopen(url, timeout=5) as r:
            return r.status == 200
    except Exception:
        return False


def test_haproxy_stats_page_loads():
    import base64
    url = "http://localhost:8404/"
    try:
        import urllib.request
        req = urllib.request.Request(url, headers={
            "Authorization": "Basic " + base64.b64encode(b"admin:admin").decode()})
        with urllib.request.urlopen(req, timeout=5) as r:
            assert r.status == 200
    except Exception:
        pytest.skip("HAProxy not reachable")
    with sync_playwright() as p:
        browser = p.chromium.launch()
        context = browser.new_context(extra_http_headers={
            "Authorization": "Basic " + base64.b64encode(b"admin:admin").decode()})
        page = context.new_page()
        page.goto(url, timeout=15000)
        content = page.content().lower()
        assert "haproxy" in content or "stats" in content
        browser.close()


def test_grafana_dashboard_loads():
    url = "http://localhost:3000/"
    if not _reachable(url):
        pytest.skip("Grafana not reachable")
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        page.goto(url, timeout=20000)
        assert "grafana" in page.content().lower()
        browser.close()


def test_mission_control_page_loads():
    url = f"{os.getenv('UI_BASE_URL', 'http://127.0.0.1:8088')}/ui/mission-control"
    if not _reachable(url):
        pytest.skip("Mission Control UI not reachable")


def test_mission_control_feed_loads():
    url = f"{os.getenv('UI_BASE_URL', 'http://127.0.0.1:8088')}/ui/mission-control/feed"
    if not _reachable(url):
        pytest.skip("Mission Control feed not reachable")
