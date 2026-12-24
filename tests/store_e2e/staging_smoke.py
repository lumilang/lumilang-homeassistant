"""WorkOS Staging smoke: one real sign-in at a hub that uses AuthKit Staging, and one device link. Run by hand only.

The store story runs on the stub stack (story.py); this is the one check that the real identity provider still lets a
person in and that a Home Assistant style device grant completes behind it. No CI job runs it: it needs a Staging user
with a password, and Staging's password sign-in may be switched off (then this check has no user to sign in with).

    E2E_STAGING=1 STAGING_EMAIL=... STAGING_PASSWORD=... [STAGING_HUB=https://lumilang-fleet-api.tail0000.ts.net] \
        python tests/store_e2e/staging_smoke.py

It makes no account of its own and changes nothing on the hub but the grant it creates, which it revokes at the end.
The password is read from the environment only and typed into AuthKit's own page; it is never printed.
"""

from __future__ import annotations

import json
import os
import sys
import time
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from playwright.sync_api import sync_playwright

HUB = os.environ.get("STAGING_HUB", "https://lumilang-fleet-api.tail0000.ts.net").rstrip("/")
CLIENT = "df-ha"  # Home Assistant's client at the hub (lumilang-fleet-api src/as/clients.ts)


def form(url: str, **fields: str) -> tuple[int, dict]:
    req = Request(url, urlencode(fields).encode(), headers={"Content-Type": "application/x-www-form-urlencoded"})
    try:
        with urlopen(req, timeout=30) as r:
            return r.status, json.loads(r.read() or b"{}")
    except Exception as err:  # an HTTPError carries the answer
        body = getattr(err, "read", lambda: b"{}")()
        return getattr(err, "code", 0), json.loads(body or b"{}")


def main() -> int:
    if os.environ.get("E2E_STAGING") != "1":
        print("staging smoke: set E2E_STAGING=1 (and STAGING_EMAIL, STAGING_PASSWORD) to run it", file=sys.stderr)
        return 2
    email, password = os.environ["STAGING_EMAIL"], os.environ["STAGING_PASSWORD"]
    with urlopen(f"{HUB}/.well-known/openid-configuration", timeout=30) as r:
        meta = json.load(r)
    _s, device = form(meta["device_authorization_endpoint"], client_id=CLIENT, label="staging smoke")
    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            **({"executable_path": os.environ["E2E_CHROME"]} if "E2E_CHROME" in os.environ else {})
        )
        try:
            page = browser.new_page()
            page.goto(device["verification_uri_complete"])
            page.locator('input[type="email"], input[name="email"]').first.fill(email, timeout=30000)
            page.get_by_role("button", name="Continue").first.click()
            pw_field = page.locator('input[type="password"]').first
            pw_field.wait_for(timeout=30000)
            pw_field.fill(password)
            page.get_by_role("button", name="Sign in").first.click()
            page.wait_for_url(lambda u: u.startswith(HUB), timeout=45000)
            if not page.locator('button[value="approve"]').count():
                page.locator("form button").first.click()
            page.locator('button[value="approve"]').click()
            page.wait_for_load_state()
            linked = page.locator("body").inner_text()[:200].replace("\n", " ")
        finally:
            browser.close()
    tokens: dict = {}
    for _ in range(10):
        status, tokens = form(
            meta["token_endpoint"],
            client_id=CLIENT,
            grant_type="urn:ietf:params:oauth:grant-type:device_code",
            device_code=device["device_code"],
        )
        if status == 200:
            break
        time.sleep(device.get("interval", 5))
    ok = "access_token" in tokens
    if ok:
        form(meta["revocation_endpoint"], client_id=CLIENT, token=tokens.get("refresh_token") or tokens["access_token"])
    print(f"staging smoke: {'PASS' if ok else 'FAIL'}: page {linked!r}; token {status}; scopes {tokens.get('scope')}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
