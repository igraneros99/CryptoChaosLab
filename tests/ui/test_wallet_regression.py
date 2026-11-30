import base64
import os
import uuid

import allure
import pytest
from playwright.sync_api import sync_playwright

BASE_URL = os.getenv("UI_BASE_URL", "http://localhost:8000")


@pytest.mark.regression
@allure.feature("Wallet UI")
@allure.story("Regression")
def test_full_flow_deposit_withdraw_swap_overdraft():
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        page.goto(BASE_URL, timeout=20000)
        with allure.step("Switch to alice workspace"):
            page.get_by_test_id("owner-btn-alice").click()
            page.wait_for_selector('[data-testid="workspace"]', timeout=15000)
        with allure.step("Create two BTC accounts"):
            for _ in range(2):
                page.select_option('[data-testid="create-form"] select[name=asset]', "BTC")
                page.fill('[data-testid="create-form"] input[name=balance]', "0")
                page.click('[data-testid="create-form"] button[type=submit]')
                page.wait_for_selector('[data-testid="account-card"]', timeout=15000)
        cards = page.get_by_test_id("account-card")
        with allure.step("Deposit 1.5 into the first account"):
            card = cards.first
            card.locator('[data-testid="tx-form"]').nth(0).locator("input.amt").fill("1.5")
            card.locator('[data-testid="tx-form"]').nth(0).locator("button").click()
            page.wait_for_selector('[data-testid="banner"]', timeout=15000)
        cards = page.get_by_test_id("account-card")
        with allure.step("Withdraw 0.5 from the first account"):
            card = cards.first
            card.locator('[data-testid="tx-form"]').nth(1).locator("input.amt").fill("0.5")
            card.locator('[data-testid="tx-form"]').nth(1).locator("button").click()
            page.wait_for_selector('[data-testid="banner"]', timeout=15000)
        with allure.step("Swap 0.25 between two accounts"):
            page.select_option('[data-testid="swap-form"] select[name=from_account_id]', index=0)
            page.select_option('[data-testid="swap-form"] select[name=to_account_id]', index=1)
            page.locator('[data-testid="swap-form"] input.amt').nth(0).fill("0.25")
            page.click('[data-testid="swap-form"] button[type=submit]')
            page.wait_for_selector('[data-testid="banner"]', timeout=15000)
        with allure.step("Verify overdraft rejection banner on small deposit"):
            cards = page.get_by_test_id("account-card")
            small = cards.last
            small.locator('[data-testid="tx-form"]').nth(1).locator("input.amt").fill("999999999")
            small.locator('[data-testid="tx-form"]').nth(1).locator("button").click()
            page.wait_for_function(
                '() => { const b = document.querySelector("[data-testid=banner]"); return b && /overdraft|rejected/i.test(b.textContent); }',
                timeout=15000,
            )
        with allure.step("Verify journal table shows transactions"):
            assert page.get_by_test_id("journal-table").is_visible()
            assert "SWAP" in page.content() or "WITHDRAWAL" in page.content() or "DEPOSIT" in page.content()
        browser.close()


@pytest.mark.regression
@allure.feature("Wallet UI")
@allure.story("Regression")
def test_haproxy_and_grafana_health():
    import urllib.request
    with allure.step("Check HAProxy stats on :8404"):
        req = urllib.request.Request("http://localhost:8404/", headers={
            "Authorization": "Basic " + base64.b64encode(b"admin:admin").decode()})
        with urllib.request.urlopen(req, timeout=5) as r:
            assert r.status == 200
    with allure.step("Check Grafana on :3000"):
        with urllib.request.urlopen("http://localhost:3000/api/health", timeout=5) as r:
            assert r.status == 200
