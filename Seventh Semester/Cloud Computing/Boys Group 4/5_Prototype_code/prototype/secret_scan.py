"""Secret scanner (stand-in for gitleaks / trufflehog / cloud secret scanning).
Matches known key formats and high-entropy values assigned to secret-like names.
Matches are masked in the output so the scanner never re-leaks what it finds."""
import math
import re
import sys
from pathlib import Path

PATTERNS = {
    "aws-access-key-id": re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    "private-key-block": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    "service-api-key": re.compile(r"\bsvc_live_[A-Za-z0-9]{16,}\b"),
    "generic-secret-assignment": re.compile(r"""(?i)(password|secret|api[_-]?key|token)\s*[:=]\s*['"]([^'"\s]{8,})['"]"""),
}


def entropy(s):
    if not s:
        return 0.0
    return -sum((s.count(c) / len(s)) * math.log2(s.count(c) / len(s)) for c in set(s))


def mask(v):
    return v[:4] + "*" * 8


def scan_text(text, name="<text>"):
    hits = []
    for n, line in enumerate(text.splitlines(), 1):
        for kind, rx in PATTERNS.items():
            m = rx.search(line)
            if not m:
                continue
            value = m.group(2) if kind == "generic-secret-assignment" else m.group(0)
            if kind == "generic-secret-assignment" and (value.startswith(("os.environ", "secretsmanager:")) or entropy(value) < 3.0):
                continue  # placeholders and references are not secrets
            hits.append({"file": name, "line": n, "kind": kind, "masked": mask(value)})
            break  # one finding per line is enough
    return hits


def scan_dir(path):
    hits = []
    for f in sorted(Path(path).rglob("*")):
        if f.is_file():
            hits += scan_text(f.read_text(errors="ignore"), str(f.relative_to(path)))
    return hits


if __name__ == "__main__":
    found = scan_dir(sys.argv[1])
    for h in found:
        print(f'{h["file"]}:{h["line"]}  {h["kind"]}  {h["masked"]}')
    print(f"{len(found)} potential secret(s)")
    sys.exit(1 if found else 0)
