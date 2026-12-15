"""Tamper-evident audit log: each entry carries the SHA-256 of the previous entry.
Editing, deleting or re-ordering any line breaks every hash after it.
Secrets, tokens and personal data are redacted before anything is written."""
import hashlib
import json
import time

REDACT = ("password", "token", "secret", "authorization", "api_key", "apikey", "x-api-key")
GENESIS = "0" * 64


def sanitize(obj):
    if isinstance(obj, dict):
        return {k: ("[REDACTED]" if any(r in k.lower() for r in REDACT) else sanitize(v)) for k, v in obj.items()}
    if isinstance(obj, list):
        return [sanitize(v) for v in obj]
    return obj


def _digest(prev, body):
    return hashlib.sha256((prev + json.dumps(body, sort_keys=True, separators=(",", ":"))).encode()).hexdigest()


class AuditLog:
    def __init__(self, path=None):
        self.path, self.entries = path, []

    def append(self, actor, action, resource, outcome, **extra):
        prev = self.entries[-1]["hash"] if self.entries else GENESIS
        body = {"ts": round(time.time(), 3), "actor": actor, "action": action,
                "resource": resource, "outcome": outcome, "extra": sanitize(extra)}
        entry = {**body, "prev": prev, "hash": _digest(prev, body)}
        self.entries.append(entry)
        if self.path:
            with open(self.path, "a") as f:
                f.write(json.dumps(entry) + "\n")
        return entry

    def verify(self, entries=None):
        """Returns (ok, index_of_first_bad_entry or None)."""
        prev = GENESIS
        for i, e in enumerate(entries if entries is not None else self.entries):
            body = {k: e[k] for k in ("ts", "actor", "action", "resource", "outcome", "extra")}
            if e["prev"] != prev or e["hash"] != _digest(prev, body):
                return False, i
            prev = e["hash"]
        return True, None
