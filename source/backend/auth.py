"""Authentication boundary for the fictional demonstration environment.

Demo credentials are public by design. Passwords and opaque session tokens are
stored as hashes. Production deployments must replace the demo identity source.
"""

from __future__ import annotations
import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone
from .common import APIError, check, one, now

DEMO_PASSWORD = "NexusDemo2026!"
ROLES = [
    ("admin", 1, "Administrator"),
    ("manager", 2, "Project Manager"),
    ("engineer", 3, "Field Engineer"),
    ("steward", 4, "Knowledge Steward"),
    ("reviewer", 5, "Independent Reviewer"),
    ("lead", 6, "Regional Lead"),
    ("partner", 7, "Partner Author"),
    ("client", 8, "Client Contact"),
    ("director", 9, "Director"),
    ("auditor", 10, "Auditor"),
    ("planner", 11, "Resource Planner"),
    ("specialist", 12, "Specialist"),
    ("alternate", 13, "Alternate Specialist"),
]
ITERATIONS = 210_000


def _hash(password, salt):
    return hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), ITERATIONS).hex()


def init_auth(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS auth_account(
            username TEXT PRIMARY KEY, professional_id INTEGER NOT NULL REFERENCES professional(id),
            role TEXT NOT NULL, display_name TEXT NOT NULL, salt TEXT NOT NULL,
            password_hash TEXT NOT NULL, enabled INTEGER NOT NULL DEFAULT 1 CHECK(enabled IN (0,1))
        );
        CREATE TABLE IF NOT EXISTS auth_session(
            token_hash TEXT PRIMARY KEY, username TEXT NOT NULL REFERENCES auth_account(username),
            expires_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_auth_expiry ON auth_session(expires_at);
        CREATE TABLE IF NOT EXISTS security_audit(
            id INTEGER PRIMARY KEY, professional_id INTEGER REFERENCES professional(id),
            action TEXT NOT NULL, target TEXT NOT NULL, at TEXT NOT NULL, outcome TEXT NOT NULL
        );
    """)
    for username, pid, display in ROLES:
        if not one(db, "SELECT username FROM auth_account WHERE username=?", (username,)):
            if one(db, "SELECT id FROM professional WHERE id=?", (pid,)):
                salt = secrets.token_hex(16)
                db.execute(
                    "INSERT INTO auth_account VALUES (?,?,?,?,?,?,1)",
                    (
                        username,
                        pid,
                        username if username != "alternate" else "specialist",
                        one(db, "SELECT name FROM professional WHERE id=?", (pid,))["name"],
                        salt,
                        _hash(DEMO_PASSWORD, salt),
                    ),
                )
    db.commit()


def public_users(db):
    return [
        dict(r)
        for r in db.execute(
            "SELECT username, role, display_name AS name FROM auth_account WHERE enabled=1 ORDER BY username"
        )
    ]


def _user(r):
    return {
        "id": r["professional_id"],
        "name": r["display_name"],
        "role": r["role"],
        "username": r["username"],
    }


def login(db, body):
    username = body.get("username")
    password = body.get("password")
    check(
        isinstance(username, str)
        and len(username) <= 80
        and isinstance(password, str)
        and len(password) <= 250,
        "Invalid credentials",
        401,
    )
    account = one(
        db, "SELECT * FROM auth_account WHERE username=? AND enabled=1", (username.strip().lower(),)
    )
    if not account:
        # Keep password computation on unsuccessful account lookups too.
        _hash(password, "00" * 16)
        raise APIError(401, "Invalid username or password")
    if not hmac.compare_digest(_hash(password, account["salt"]), account["password_hash"]):
        raise APIError(401, "Invalid username or password")
    token = secrets.token_urlsafe(32)
    expires = (
        (datetime.now(timezone.utc) + timedelta(hours=8))
        .isoformat(timespec="seconds")
        .replace("+00:00", "Z")
    )
    db.execute("DELETE FROM auth_session WHERE expires_at<=?", (now(),))
    db.execute(
        "INSERT INTO auth_session VALUES (?,?,?)",
        (hashlib.sha256(token.encode()).hexdigest(), account["username"], expires),
    )
    audit(db, _user(account), "login", "session", "success")
    return {"token": token, "user": _user(account)}


def authenticate(db, header):
    check(isinstance(header, str) and header.startswith("Bearer "), "Authentication required", 401)
    token = header[7:]
    check(20 <= len(token) <= 100, "Authentication required", 401)
    record = one(
        db,
        "SELECT a.* FROM auth_session s JOIN auth_account a ON a.username=s.username WHERE s.token_hash=? AND s.expires_at>? AND a.enabled=1",
        (hashlib.sha256(token.encode()).hexdigest(), now()),
    )
    check(record is not None, "Session expired; please sign in", 401)
    return _user(record)


def logout(db, header, user):
    db.execute(
        "DELETE FROM auth_session WHERE token_hash=?",
        (hashlib.sha256(header[7:].encode()).hexdigest(),),
    )
    audit(db, user, "logout", "session", "success")


def audit(db, user, action, target, outcome="success"):
    db.execute(
        "INSERT INTO security_audit(professional_id,action,target,at,outcome) VALUES (?,?,?,?,?)",
        (user["id"] if user else None, action, str(target)[:200], now(), outcome),
    )
