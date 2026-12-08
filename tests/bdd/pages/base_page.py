"""Base page for Playwright UI tests. No raw locators outside this file."""

import os

from playwright.sync_api import Page, expect

BASE_URL = os.getenv("BASE_URL", os.getenv("UI_BASE_URL", "http://127.0.0.1:8088"))


class BasePage:
    def __init__(self, page: Page):
        self.page = page

    @classmethod
    def open(cls, page: Page, path: str = "/"):
        obj = cls(page)
        page.goto(f"{BASE_URL}{path}", timeout=30000)
        return obj

    def title_text(self) -> str:
        return self.page.get_by_test_id("header-title").inner_text()

    def content(self) -> str:
        return self.page.content()
