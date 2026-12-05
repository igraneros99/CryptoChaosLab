from .base_page import BasePage, BASE_URL


class MissionControlPage(BasePage):
    def load(self):
        self.page.goto(f"{BASE_URL}/ui/mission-control", timeout=30000)
        return self

    def feed_visible(self) -> bool:
        return self.page.get_by_test_id("mission-feed").is_visible()

    def mission_control_ok(self) -> bool:
        return "Mission Control" in self.page.content() or "mission" in self.page.content().lower()
