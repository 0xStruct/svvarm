"""Run directly while svvarm dashboard is listening on port 8732."""

from http.server import ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread

from playwright.sync_api import expect, sync_playwright

from svvarm.dashboard import handler
from svvarm.interventions import publish, stage
from svvarm.memory import Memory
from svvarm.synthetic import semantic


def check_structured_memory(browser):
    with TemporaryDirectory() as tmp:
        store = Memory(Path(tmp) / "test.db")
        store.record("a", "decision", "preview", "Keep fractions", evidence="spec:5")
        store.record(
            "a",
            "decision",
            "preview",
            "Keep exact width",
            evidence="spec:6",
            supersedes=1,
        )
        store.record(
            "b",
            "intent",
            "preview",
            "Build the preview",
            resources=["src/preview.py"],
            completion_checks=["Test <width>"],
        )
        with ThreadingHTTPServer(("127.0.0.1", 0), handler(store, False)) as server:
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                page = browser.new_page(viewport={"width": 390, "height": 930})
                page.goto(f"http://127.0.0.1:{server.server_port}")
                expect(page.locator("#evidence")).to_contain_text("Test <width>")
                expect(page.locator("#evidence")).to_contain_text("src/preview.py")
                expect(page.locator("#evidence")).not_to_contain_text("Keep fractions")
                page.get_by_role("link", name="Memory", exact=True).click()
                expect(page.locator("#rows")).to_contain_text("Superseded by · #2")
                expect(page.locator("#rows")).to_contain_text("Supersedes · #1")
                assert page.evaluate("document.body.scrollWidth<=innerWidth")
                page.close()
            finally:
                server.shutdown()
                thread.join()


def check_interventions(browser):
    with TemporaryDirectory() as tmp:
        store = Memory(Path(tmp) / "swarm.db")
        events, expected, cutoff = semantic(203)
        stage(store, events[:cutoff])
        target = expected[0]
        status = publish(
            store,
            {
                "recipient": target.agent,
                "intent": target.intent,
                "citations": sorted(target.evidence),
                "action": target.action,
                "priority": "urgent",
                "uncertainty": "low",
            },
            set(range(1, cutoff + 1)),
            expected,
            "Plan milestone",
            "synthetic live",
        )
        assert status == "delivered"
        alert = store.inbox(target.agent)[0]
        store.record_outcome(target.agent, alert["id"], "useful")
        with ThreadingHTTPServer(("127.0.0.1", 0), handler(store, False)) as server:
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                for width in (1350, 390):
                    page = browser.new_page(viewport={"width": width, "height": 930})
                    page.goto(f"http://127.0.0.1:{server.server_port}")
                    for label in (
                        target.agent,
                        target.action,
                        "synthetic live",
                        "Plan milestone",
                        "Outcome useful",
                        "Unread",
                    ):
                        expect(page.locator("#evidence")).to_contain_text(label)
                    assert page.evaluate("document.body.scrollWidth<=innerWidth")
                    page.close()
            finally:
                server.shutdown()
                thread.join()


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
        expect(p.locator("#evidence")).to_contain_text("saved replay")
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
            if tab == "Connect":
                expect(
                    p.get_by_text(".agents/mcp_config.json", exact=True)
                ).to_be_visible()
                expect(p.get_by_text("svvarm check", exact=True)).to_be_visible()
        assert not errors, errors
        p.close()
    check_structured_memory(browser)
    check_interventions(browser)
    browser.close()
print("Browser checks passed")
