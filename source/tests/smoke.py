"""Smoke test of a deployed instance, local or hosted.

Run: python3 tests/smoke.py http://127.0.0.1:8000
"""
import json
import sys
import time
import urllib.error
import urllib.request

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000").rstrip("/")


def call(path, body=None, token=None):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    data = None if body is None else json.dumps(body).encode()
    try:
        with urllib.request.urlopen(
                urllib.request.Request(BASE + path, data, headers), timeout=30) as reply:
            return reply.status, reply.read()
    except urllib.error.HTTPError as error:
        return error.code, error.read()


def expect(label, passed):
    print(("PASS  " if passed else "FAIL  ") + label)
    if not passed:
        sys.exit(1)


for _ in range(60):
    try:
        if call("/api/health")[0] == 200:
            break
    except OSError:
        pass
    time.sleep(1)
expect(f"health check answers at {BASE}", call("/api/health")[0] == 200)
expect("web client is served", b"Asterion Nexus" in call("/")[1])
expect("service worker and manifest are served",
       all(call(p)[0] == 200 for p in ("/sw.js", "/manifest.webmanifest")))
expect("API refuses requests without a session", call("/api/knowledge")[0] == 401)

demo = json.loads(call("/api/demo-users")[1])
tokens = {}
for user in demo["users"]:
    status, raw = call("/api/login", {"username": user["username"], "password": demo["password"]})
    tokens[user["username"]] = json.loads(raw).get("token")
expect(f"all {len(tokens)} demonstration identities sign in", all(tokens.values()))

assembly = json.loads(call("/api/components", token=tokens["admin"])[1])
for part in assembly["components"]:
    status, _ = call(part["path"], token=tokens["manager"])
    expect(f"{part['component']}: {part['system_interface']} at {part['path']}", status == 200)
expect(f"{len(assembly['external_services'])} simulated external services are connected",
       len(assembly["external_services"]) == 4)
expect("server refuses an unauthorised role",
       call("/api/authority/revoke", {"grant_id": 1}, tokens["engineer"])[0] == 403)
print("Deployment verified.")
