"""Run directly while svvarm dashboard is listening on port 8732."""

from pathlib import Path

from playwright.sync_api import expect, sync_playwright

with sync_playwright() as pw:
    browser = pw.chromium.launch(channel="chrome")
    for width in [1350, 390]:
        p = browser.new_page(viewport={"width": width, "height": 930})
        errors = []
        p.on("pageerror", lambda e, errors=errors: errors.append(str(e)))
        p.on(
            "request",
            lambda req, errors=errors: (
                errors.append(req.url)
                if not req.url.startswith("http://127.0.0.1:8732/")
                else None
            ),
        )
        p.goto("http://127.0.0.1:8732")
        p.wait_for_selector(".arc", timeout=3500)
        assert p.locator(".item").count() == 12
        Path(".local").mkdir(exist_ok=True)
        p.screenshot(path=f".local/monitor{width}.png", full_page=True)
        p.locator(".item").nth(2).click()
        assert "Atlas-68" in p.locator("#evidence").inner_text()
        for tab, test in [
            ("Memory", "input"),
            ("Benchmark", "table"),
            ("Connect", "pre"),
            ("Monitor", ".arc"),
        ]:
            p.get_by_role("link", name=tab, exact=True).click()
            p.wait_for_selector(test, timeout=2500)
            assert p.evaluate("document.body.scrollWidth<=innerWidth"), tab
            if tab == "Memory":
                p.fill("input", "Gemini-19")
                expect(p.locator(".record b").first).to_have_text("Gemini-19")
            if tab == "Benchmark":
                assert p.locator("tbody tr").count() == 4
        assert not errors, errors
        p.close()
    browser.close()
print("Browser checks passed")
