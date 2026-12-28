"""Browser regression tests for the static board.

Run: python -m playwright install chromium
     python -m unittest discover -s tests -p test_board_ui.py
"""
import functools
import json
import os
import re
import threading
import unittest
from collections import Counter
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

try:
    from playwright.sync_api import expect, sync_playwright
except ImportError:
    raise unittest.SkipTest("Install Playwright to run browser checks")

ROOT = Path(__file__).resolve().parents[1]
LISTINGS = json.loads((ROOT / "data/opportunities.json").read_text())["listings"]


def listing_count(count):
    return f"{count} listing" + ("" if count == 1 else "s")


def search_text(row):
    fields = ("title", "host", "location", "track", "level", "kind", "status")
    values = [row.get(field) or "" for field in fields] + (row.get("flags") or [])
    return " ".join(values).lower()


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


class BoardUI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        handler = functools.partial(QuietHandler, directory=str(ROOT))
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.url = f"http://127.0.0.1:{cls.server.server_port}/docs/"
        cls.playwright = sync_playwright().start()
        options = {"headless": True}
        if os.environ.get("BOARD_CHROMIUM"):
            options["executable_path"] = os.environ["BOARD_CHROMIUM"]
        cls.browser = cls.playwright.chromium.launch(**options)

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.playwright.stop()
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join()

    def setUp(self):
        self.page = self.browser.new_page(viewport={"width": 1440, "height": 900})
        self.errors = []
        self.page.on("pageerror", lambda error: self.errors.append(str(error)))
        self.page.goto(self.url)
        expect(self.page.locator("#count")).to_have_text(listing_count(len(LISTINGS)))

    def tearDown(self):
        self.page.close()
        self.assertFalse(self.errors)

    def test_search_and_rendering(self):
        page = self.page
        first = page.locator(".listing").first.element_handle()
        title = page.locator(".listing h2").first.inner_text()
        search = page.locator("#search")
        search.fill(title)
        keywords = title.lower().split()
        matches = sum(all(word in text for word in keywords) for text in map(search_text, LISTINGS))
        expect(page.locator("#count")).to_have_text(listing_count(matches))
        expect(page.locator(".listing h2").first).to_have_text(title)
        # A retained row must not be destroyed and rebuilt when filters change.
        self.assertTrue(first.evaluate('(node) => node === document.querySelector(".listing")'))
        page.locator("#location-search").fill("nonexistent-location-29374")
        expect(page.locator("#count")).to_have_text("0 listings")
        expect(page.locator("#list")).to_have_text("No matching listings.")
        page.locator("#clear").click()
        expect(page.locator("#count")).to_have_text(listing_count(len(LISTINGS)))
        self.assertTrue(first.evaluate('(node) => node === document.querySelector(".listing")'))
        if len(LISTINGS) > 30:
            page.locator("#next").click()
            expect(page.locator("#page-label")).to_have_text(f"31–{min(60, len(LISTINGS))} of {len(LISTINGS)}")
            page.locator("#prev").click()
            self.assertTrue(first.evaluate('(node) => node === document.querySelector(".listing")'))

    def test_category_counts(self):
        def category(row):
            if row["kind"] != "job":
                return row["kind"]
            return {
                "Intern": "intern", "Entry": "entry", "Postdoc": "academic",
                "Mid": "experienced", "Senior": "experienced",
            }.get(row["level"], "academic")

        for key, count in Counter(category(row) for row in LISTINGS).items():
            self.page.locator(f'[data-tab="{key}"]').click()
            expect(self.page.locator("#count")).to_have_text(listing_count(count))

    def test_keyboard_focus_and_dropdowns(self):
        page = self.page
        search = page.locator("#search")
        location = page.locator("#location-search")
        track = page.get_by_role("button", name="Discipline: All disciplines")
        sort = page.get_by_role("button", name="Sort by: Newest first")
        bounds = search.bounding_box()
        search.click()
        expect(search).to_be_focused()
        self.assertEqual(bounds, search.bounding_box())
        self.assertEqual(search.evaluate("(node) => getComputedStyle(node).outlineStyle"), "none")
        self.assertNotEqual(search.evaluate("(node) => getComputedStyle(node).boxShadow"), "none")
        page.keyboard.press("Tab")
        expect(location).to_be_focused()
        page.keyboard.press("Tab")
        expect(track).to_be_focused()
        page.keyboard.press("ArrowDown")
        menu = page.get_by_role("listbox", name="Discipline")
        expect(menu).to_be_visible()
        page.keyboard.press("ArrowDown")
        chosen = menu.get_by_role("option").nth(1).inner_text()
        page.keyboard.press("Enter")
        expect(page.get_by_role("button", name=f"Discipline: {chosen}")).to_be_focused()
        count = sum(row.get("track") == chosen for row in LISTINGS)
        expect(page.locator("#count")).to_have_text(listing_count(count))
        page.locator("#clear").click()
        sort.click()
        page.keyboard.press("End")
        page.keyboard.press("Enter")
        expect(page.get_by_role("button", name="Sort by: Organization A–Z")).to_be_focused()
        self.assertTrue(page.locator(".company").evaluate_all("(nodes) => nodes.every((n, i) => i === 0 || nodes[i-1].textContent.localeCompare(n.textContent) <= 0)"))
        page.locator("#clear").click()
        track.click()
        page.keyboard.press("Escape")
        expect(track).to_be_focused()
        expect(menu).to_be_hidden()
        track.click()
        page.keyboard.press("Tab")
        expect(sort).to_be_focused()
        expect(menu).to_be_hidden()
        track.click()
        sort.click()
        expect(menu).to_be_hidden()
        page.locator("h1").click()
        expect(page.get_by_role("listbox", name="Sort by")).to_be_hidden()
        page.emulate_media(forced_colors="active")
        search.focus()
        self.assertEqual(search.evaluate("(node) => getComputedStyle(node).outlineStyle"), "solid")

    def test_responsive_controls(self):
        page = self.page
        for width, height in [(1920,1080),(1440,900),(1024,768),(800,700),(768,1024),(600,800),(520,700),(390,844),(360,640),(320,568)]:
            with self.subTest(width=width, height=height):
                page.set_viewport_size({"width": width, "height": height})
                page.evaluate("window.scrollTo(0,0)")
                self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
                filters = page.locator("#filters")
                if filters.is_visible() and filters.get_attribute("aria-expanded") == "false":
                    filters.click()
                for label in ("Discipline", "Sort by"):
                    trigger = page.get_by_role("button", name=re.compile("^" + re.escape(label) + ":"))
                    trigger.click()
                    menu = page.get_by_role("listbox", name=label)
                    expect(menu).to_be_visible()
                    box = menu.bounding_box()
                    self.assertTrue(box["x"] >= -1 and box["x"] + box["width"] <= width + 1, box)
                    self.assertTrue(box["y"] >= -1 and box["y"] + box["height"] <= height + 1, box)
                    page.keyboard.press("Escape")
                    expect(menu).to_be_hidden()
                self.assertTrue(page.locator(".filter-value").last.evaluate("(node) => node.scrollWidth <= node.clientWidth + 1"))

    def test_shared_category_and_pagination(self):
        page = self.page
        if len(LISTINGS) > 30:
            page.locator("#next").click()
            expect(page).to_have_url(re.compile("page=2"))
            page.reload()
            expect(page.locator("#page-label")).to_have_text(re.compile("^31"))
        tab = page.locator(".tab:visible").nth(1)
        category = tab.get_attribute("data-tab")
        tab.click()
        expect(page).to_have_url(self.url + "?type=" + category)
        page.set_viewport_size({"width": 390, "height": 844})
        page.reload()
        expect(page.locator("#mobile-type")).to_have_value(category)
        page.locator("#mobile-type").select_option("all")
        expect(page.locator("#count")).to_have_text(listing_count(len(LISTINGS)))
        expect(page).to_have_url(self.url)

    def test_row_links_and_date_labels(self):
        page = self.page
        entries = [
            {"host": "Lab", "title": "Older job", "kind": "job", "level": "Intern",
             "posted": "2025-09-16", "last_seen": "2026-12-27", "url": "https://example.org/job"},
            {"host": "Lab", "title": "Undated job", "kind": "job", "level": "Mid",
             "first_seen": "2026-12-26", "baseline": True, "last_seen": "2026-12-27",
             "level_unspecified": True, "track": "Software", "url": "https://example.org/other"},
            {"host": "Lab", "title": "Research", "kind": "program",
             "deadline": "2027-01-01", "review_note": "Check", "url": "https://example.org/program"},
            {"host": "Lab", "title": "Grant", "kind": "reu",
             "award_end": "2027-12-31", "url": "https://example.org/award"},
        ]
        page.route("**/opportunities.json", lambda route: route.fulfill(
            json={"updated": "2026-12-27", "listings": entries}))
        page.reload()
        expect(page.locator("#count")).to_have_text("4 listings")
        rows = page.locator(".listing")
        expect(rows.nth(0).locator(".date")).to_contain_text("Sep 16, 2025")
        expect(rows.nth(0).locator(".date")).to_contain_text("Last seen Dec 27, 2026")
        expect(rows.nth(1).locator(".date")).to_contain_text("Last seen")
        expect(rows.nth(1)).not_to_contain_text("Mid-level")
        expect(rows.nth(2)).to_contain_text("Verify deadline")
        expect(rows.nth(3)).to_contain_text("Funding ends")
        # The far edge of the row activates the same native link as the title.
        page.route("https://example.org/job", lambda route: route.fulfill(body="Job"))
        box = rows.first.bounding_box()
        page.mouse.click(box["x"] + box["width"] - 8, box["y"] + 20)
        expect(page).to_have_url("https://example.org/job")

    def test_touch_selection(self):
        context = self.browser.new_context(viewport={"width":390,"height":844}, is_mobile=True, has_touch=True)
        try:
            page = context.new_page()
            page.goto(self.url)
            expect(page.locator("#count")).to_have_text(listing_count(len(LISTINGS)))
            expect(page.locator("#location-search")).to_be_hidden()
            self.assertLess(page.locator(".listing h2").first.bounding_box()["y"], 330)
            page.locator("#filters").tap()
            page.get_by_role("button", name="Discipline: All disciplines").tap()
            menu = page.get_by_role("listbox", name="Discipline")
            chosen = menu.get_by_role("option").nth(1).inner_text()
            menu.get_by_role("option").nth(1).tap()
            total = sum(row.get("track") == chosen for row in LISTINGS)
            expect(page.locator("#count")).to_have_text(listing_count(total))
            page.locator("#show-results").tap()
            expect(page.locator("#location-search")).to_be_hidden()
            expect(page.locator("#filters")).to_be_focused()
            page.reload()
            expect(page.locator("#count")).to_have_text(listing_count(total))
            expect(page.locator("#track")).to_have_value(chosen)
        finally:
            context.close()
