import os
import uuid

import allure
import pytest
from playwright.sync_api import sync_playwright

BASE_URL = os.getenv("UI_BASE_URL", "http://localhost:8000")


@pytest.mark.smoke
@allure.feature("Wallet UI")
@allure.story("Smoke")
def test_wallet_home_page_loads():
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        with allure.step("Navigate to wallet home"):
            resp = page.goto(BASE_URL, timeout=20000)
            assert resp.status == 200
        with allure.step("Verify dark-themed UI rendered"):
            assert "Crypto Chaos Lab" in page.content()
            assert page.get_by_test_id("header-title").is_visible()
        browser.close()


@pytest.mark.smoke
@allure.feature("Wallet UI")
@allure.story("Smoke")
def test_alice_workspace_creates_account_and_deposits():
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        page.goto(BASE_URL, timeout=20000)
        with allure.step("Switch to alice workspace"):
            page.get_by_test_id("owner-btn-alice").click()
            page.wait_for_selector('[data-testid="workspace"]', timeout=15000)
            page.wait_for_selector('[data-testid="banner"], .panel', timeout=15000)
        with allure.step("Create a BTC account"):
            page.select_option('[data-testid="create-form"] select[name=asset]', "BTC")
            page.fill('[data-testid="create-form"] input[name=balance]', "0")
            page.click('[data-testid="create-form"] button[type=submit]')
            page.wait_for_selector('[data-testid="account-card"]', timeout=15000)
        with allure.step("Execute a deposit on the new account"):
            card = page.get_by_test_id("account-card").first
            card.locator('[data-testid="tx-form"]').first.locator("input.amt").fill("0.01")
            card.locator('[data-testid="tx-form"]').first.locator("button").click()
            page.wait_for_selector('[data-testid="banner"]', timeout=15000)
        with allure.step("Verify success banner or settled journal row"):
            content = page.content()
            assert "settled" in content.lower() or "DEPOSIT" in content
        browser.close()
