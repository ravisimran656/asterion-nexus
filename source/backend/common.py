"""Transport-independent validation and component helpers."""

from __future__ import annotations
import hashlib
import json
from datetime import datetime, timezone, date


class APIError(Exception):
    def __init__(self, status: int, message: str, details=None):
        super().__init__(message)
        self.status = status
        self.message = message
        self.details = details


def check(condition, message, status=400):
    if not condition:
        raise APIError(status, message)


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def today():
    return date.today().isoformat()


def one(db, query, params=()):
    row = db.execute(query, params).fetchone()
    return dict(row) if row else None


def rows(db, query, params=()):
    return [dict(row) for row in db.execute(query, params)]


def insert(db, table, data):
    # Table and field names come exclusively from component-defined literals.
    cols = ",".join(data)
    marks = ",".join("?" for _ in data)
    cur = db.execute(f"INSERT INTO {table} ({cols}) VALUES ({marks})", tuple(data.values()))
    return cur.lastrowid


def fetch(db, table, ident):
    obj = one(db, f"SELECT * FROM {table} WHERE id=?", (ident,))
    check(obj is not None, "Record not found", 404)
    return obj


def iso(value, name="Date"):
    check(isinstance(value, str) and 1 <= len(value) <= 40, f"{name} must be an ISO date/time")
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        raise APIError(400, f"{name} must be an ISO date/time")


def active(start, end, moment=None):
    moment = moment or datetime.now(timezone.utc)
    return (not start or iso(start) <= moment) and (not end or moment < iso(end))


def required(data, key, max_len=3000):
    value = data.get(key)
    check(isinstance(value, str) and value.strip(), f'{key.replace("_"," ").title()} is required')
    check(len(value) <= max_len, f'{key.replace("_"," ").title()} is too long')
    return value.strip()


def optional(data, key, default="", max_len=3000):
    value = data.get(key, default)
    check(isinstance(value, str) and len(value) <= max_len, f'Invalid {key.replace("_"," ")}')
    return value.strip()


def ident(data, key):
    value = data.get(key)
    try:
        value = int(value)
    except (ValueError, TypeError):
        raise APIError(400, f'{key.replace("_"," ").title()} must identify a record')
    check(value > 0, f'{key.replace("_"," ").title()} must identify a record')
    return value


def fingerprint(data):
    payload = json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def roles(user, *allowed):
    check(
        user["role"] in allowed or user["role"] == "admin",
        "Your role is not authorised for this action",
        403,
    )


def field(name, label=None, type="text", required=True, options=None, placeholder=None, value=None):
    d = {
        "name": name,
        "label": label or name.replace("_", " ").title(),
        "type": type,
        "required": required,
    }
    if options is not None:
        d["options"] = options
    if placeholder is not None:
        d["placeholder"] = placeholder
    if value is not None:
        d["value"] = value
    return d


def options(values):
    return [{"value": v, "label": str(label)} for v, label in values]


def choices(db, query, params=()):
    return options((r[0], r[1]) for r in db.execute(query, params))


def action(key, label, description, *fields):
    return {"key": key, "label": label, "description": description, "fields": list(fields)}


def section(key, title, items):
    return {"key": key, "title": title, "rows": items}


def response(message, **data):
    return {"message": message, "data": data}
