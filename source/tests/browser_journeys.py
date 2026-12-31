"""End-to-end journeys through the web client in a real browser.

Needs a freshly started server and Playwright (pip install playwright).
Run: python3 tests/browser_journeys.py http://127.0.0.1:8000
Set CHROMIUM_PATH to use an installed browser. Screenshots go to evidence/screenshots.
"""
import os
import sys
from datetime import datetime, timedelta
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000").rstrip("/")
SHOTS = Path("evidence/screenshots")
PHONE = {"width": 390, "height": 844}
DESKTOP = {"width": 1366, "height": 900}


def local(**delta):
    return (datetime.now() + timedelta(**delta)).strftime("%Y-%m-%dT%H:%M")


class Client:
    """One signed-in browser session."""

    def __init__(self, browser, role, viewport=PHONE):
        self.context = browser.new_context(viewport=viewport, device_scale_factor=2)
        self.page = self.context.new_page()
        self.errors = []
        self.page.on("pageerror", lambda e: self.errors.append(str(e)))
        self.page.goto(BASE)
        self.page.wait_for_selector(f"#demo-role option[value={role}]", state="attached")
        self.page.select_option("#demo-role", role)
        self.role = role

    def sign_in(self):
        self.page.get_by_role("button", name="Sign in", exact=True).click()
        self.page.wait_for_selector(".overview-hero")
        return self

    def open(self, route):
        self.page.goto(f"{BASE}/#/{route}")
        self.page.wait_for_selector(f"[data-route={route}][aria-current=page]", state="attached")
        self.page.wait_for_selector(".skeleton", state="detached")
        return self

    def fill(self, key, **values):
        self.page.select_option("#workflow-select", key)
        for name, value in values.items():
            control = self.page.locator(f"#action-{key}-{name}")
            if control.evaluate("e => e.tagName") == "SELECT":
                control.select_option(value) if isinstance(value, str) else control.select_option(
                    index=value)
            else:
                control.fill(value)
        return self

    def submit(self):
        self.page.locator(".action-form button[type=submit]").click()
        return self

    def sees(self, text):
        expect(self.page.locator(".notice", has_text=text).first).to_be_visible()
        return self

    def shot(self, name, selector=None):
        if selector:
            self.page.locator(selector).first.scroll_into_view_if_needed()
        else:
            self.page.evaluate("window.scrollTo(0, 0)")
        self.page.wait_for_timeout(150)
        self.page.screenshot(path=str(SHOTS / f"{name}.png"))
        return self

    def close(self):
        assert not self.errors, (self.role, self.errors)
        self.context.close()


def passed(text):
    print("PASS  " + text)


def main():
    SHOTS.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH"))

        login = Client(browser, "manager").shot("01-login-phone")
        login.sign_in().shot("02-overview-phone")
        login.close()
        wide = Client(browser, "manager", DESKTOP).sign_in().shot("03-overview-desktop")
        wide.open("knowledge").shot("04-knowledge-desktop").close()
        passed("sign-in and overview on phone and desktop")

        # Figure 15 and Figure 7: capture offline, synchronise, reconcile.
        engineer = Client(browser, "engineer").sign_in().open("inspections")
        engineer.page.evaluate("navigator.serviceWorker.ready.then(() => true)")
        engineer.page.wait_for_function(
            "caches.open('nexus-shell-v1').then(c => c.keys()).then(k => k.length === 5)")
        finding = dict(record_id="2", edition_id="3", parent_revision_id="2",
                       signer_name="Liam Clarke")
        engineer.fill("sync", **finding, findings="Isolation verified at panel A.").submit()
        engineer.sees("Inspection synchronised").shot("05-inspection-synchronised")
        engineer.context.set_offline(True)
        engineer.page.reload()
        engineer.page.wait_for_selector("#workflow-select")
        engineer.sees("Offline mode").shot("06-offline-reload")
        engineer.fill("sync", **finding, findings="Panel B label missing; recorded offline.")
        engineer.page.get_by_role("button", name="Save as offline draft").click()
        engineer.sees("Inspection saved on this device").shot("07-offline-queue", ".queue-item")
        passed("application reloads and stores an inspection with no connection")
        engineer.context.set_offline(False)
        engineer.page.get_by_role("button", name="Synchronise", exact=True).click()
        engineer.sees("held for review: concurrent revision").shot("08-concurrent-revision")
        engineer.close()
        passed("offline draft synchronises and the concurrent revision is held")

        manager = Client(browser, "manager").sign_in().open("inspections")
        option = "#action-reconcile-revision_a_id option"
        manager.page.select_option("#workflow-select", "reconcile")
        labels = manager.page.locator(option).all_inner_texts()
        first = next(i for i, t in enumerate(labels) if "HB-INS-025 - revision 2" in t)
        second = next(i for i, t in enumerate(labels) if "HB-INS-025 - revision 3" in t)
        manager.fill("reconcile", record_id="2", revision_a_id=first, revision_b_id=second,
                     findings="Panel A verified. Panel B label to be replaced.").submit()
        manager.sees("both originals preserved").shot("09-reconciled")
        manager.shot("10-revisions", "#section-revisions")
        manager.close()
        passed("manager consolidates both revisions")

        # Specialist replacement with renewed client approval.
        planner = Client(browser, "planner").sign_in().open("assignments")
        planner.fill("replace", assignment_id="1", professional_id="13",
                     required_expertise="Structural inspection", starts_at=local(days=6),
                     ends_at=local(days=8), reassessment="Travel and site access confirmed.")
        planner.submit().sees("fresh client approval")
        newest = planner.page.locator("#action-hold-assignment_id option")
        planner.page.select_option("#workflow-select", "hold")
        planner.fill("hold", assignment_id=next(
            i for i, t in enumerate(newest.all_inner_texts()) if "#3 " in t)).submit()
        planner.sees("hold created").fill("confirm", assignment_id="3").submit()
        planner.sees("Fresh client acceptance is required").shot(
            "11-confirmation-refused", ".result-box .notice")
        client = Client(browser, "client").sign_in().open("assignments")
        client.fill("accept", assignment_id="3", decision="approved").shot("12-client-acceptance")
        client.submit().sees("Client decision recorded").close()
        planner.open("dashboard").open("assignments").fill("confirm", assignment_id="3").submit()
        planner.sees("confirmed atomically").shot("13-assignment-confirmed").close()
        passed("replacement needs a new client approval before confirmation")

        # Figure 14: withdrawal and its effect on reuse.
        partner = Client(browser, "partner").sign_in().open("knowledge")
        partner.fill("withdraw", contribution_id="1").submit()
        partner.sees("historical evidence preserved").shot("14-withdrawal").close()
        reuse = Client(browser, "engineer").sign_in().open("reporting")
        reuse.fill("reuse", project_id="1", resource_id="1", classification="direct",
                   classification_reason="Repeat inspection").submit()
        reuse.sees("A withdrawal limits future reuse").shot("15-reuse-refused", ".result-box .notice")
        reuse.close()
        passed("withdrawn contribution blocks reuse and keeps evidence")

        # Figure 16: release and suppression.
        director = Client(browser, "director", DESKTOP).sign_in().open("reporting")
        period = dict(project_id="1", audience="director", period_start=local(days=-29)[:10],
                      period_end=local(days=1)[:10])
        director.fill("release", metric_name="reuse_events", **period).submit()
        director.sees("release approved")
        director.fill("release", metric_name="confirmed_assignments", **period).submit()
        director.sees("withheld by disclosure policy").shot("16-disclosure-desktop")
        director.open("dashboard").shot("17-director-dashboard").close()
        passed("safe metric is released and small count is withheld")

        # Temporary access request.
        admin = Client(browser, "admin", DESKTOP).sign_in().open("authority")
        admin.fill("revoke", grant_id=next(
            i for i, t in enumerate(admin.page.locator(
                "#action-revoke-grant_id option").all_inner_texts()) if "Priya Shah" in t)
            if admin.page.select_option("#workflow-select", "revoke") else 0).submit()
        admin.sees("Authority revoked")
        planner = Client(browser, "planner").sign_in().open("authority")
        planner.fill("request-access", project_id="1", scope="manage", expires_at=local(days=3))
        planner.submit().sees("an administrator must approve").shot("18-access-request").close()
        admin.open("dashboard").open("authority").fill(
            "decide-access", grant_id=1, decision="approve").submit()
        admin.sees("Temporary access approved").shot("19-access-approved").close()
        passed("temporary access is requested, approved and audited")

        search = Client(browser, "engineer").sign_in().open("search")
        search.page.fill("#resource-query", "structural")
        search.page.get_by_role("button", name="Search", exact=True).click()
        search.page.wait_for_selector(".record-card")
        search.shot("20-search").close()
        browser.close()
    print("All journeys passed.")


if __name__ == "__main__":
    main()
