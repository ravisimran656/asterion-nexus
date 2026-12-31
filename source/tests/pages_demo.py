"""Workflows across roles on the GitHub Pages demonstration, in one shared browser.

Run: python3 tests/pages_demo.py http://127.0.0.1:8000/asterion-nexus/
"""
import os
import sys
from datetime import datetime, timedelta

from playwright.sync_api import expect, sync_playwright

URL = sys.argv[1]


def main():
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH"))
        context = browser.new_context(viewport={"width": 390, "height": 844})
        page = context.new_page()
        page.set_default_timeout(60000)
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(URL)

        def sign_in(role, route):
            page.wait_for_selector(f"#demo-role option[value={role}]", state="attached")
            page.select_option("#demo-role", role)
            page.get_by_role("button", name="Sign in", exact=True).click()
            page.wait_for_selector("[data-connection]")
            page.evaluate("route => { location.hash = '#/' + route }", route)
            page.wait_for_selector(f"[data-route={route}][aria-current=page]", state="attached")
            page.wait_for_selector("#workflow-select")

        def run(key, message, submit=True, **values):
            page.select_option("#workflow-select", key)
            for name, value in values.items():
                control = page.locator(f"#action-{key}-{name}")
                if control.evaluate("e => e.tagName") == "SELECT":
                    control.select_option(value)
                else:
                    control.fill(value)
            if submit:
                page.locator(".action-form button[type=submit]").click()
                expect(page.locator(".notice", has_text=message).first).to_be_visible()

        def sign_out():
            page.get_by_role("button", name="Sign out").click()

        finding = dict(record_id="2", edition_id="3", parent_revision_id="2")
        sign_in("engineer", "inspections")
        run("sync", "Inspection synchronised", findings="Panel A verified.",
            signer_name="Liam Clarke", **finding)
        page.reload()  # the service worker now controls the page and caches every file
        page.wait_for_selector("#workflow-select")
        context.set_offline(True)
        page.reload()
        expect(page.locator(".notice", has_text="Offline mode")).to_be_visible()
        run("sync", "", submit=False, findings="Panel B label missing.", **finding)
        page.get_by_role("button", name="Save as offline draft").click()
        context.set_offline(False)
        page.get_by_role("button", name="Synchronise", exact=True).click()
        expect(page.locator(".notice", has_text="concurrent revision").first).to_be_visible()
        print("PASS  offline inspection is stored, synchronised and held for review")
        sign_out()

        sign_in("manager", "inspections")
        run("reconcile", "both originals preserved", record_id="2", revision_a_id="4",
            revision_b_id="5", findings="Consolidated finding.")
        sign_out()
        print("PASS  manager consolidates both revisions")

        sign_in("director", "reporting")
        today = datetime.now()
        run("release", "release approved", project_id="1", metric_name="reuse_events",
            audience="director", period_start=(today - timedelta(days=29)).strftime("%Y-%m-%d"),
            period_end=(today + timedelta(days=1)).strftime("%Y-%m-%d"))
        sign_out()
        print("PASS  director releases a safe metric")

        sign_in("partner", "knowledge")
        run("withdraw", "historical evidence preserved", contribution_id="1")
        sign_out()
        page.reload()
        sign_in("engineer", "reporting")
        run("reuse", "A withdrawal limits future reuse", project_id="1", resource_id="1",
            classification="direct", classification_reason="Repeat inspection")
        print("PASS  withdrawal persists after a reload and blocks reuse")
        assert not errors, errors
        browser.close()
    print("Pages demonstration verified.")


if __name__ == "__main__":
    main()
