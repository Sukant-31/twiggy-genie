#!/usr/bin/env python3
"""Scan text on stdin for secrets: `git diff --cached | python scripts/check_secrets.py`. Exits 1 on a hit and
prints only line numbers and kinds, never the value itself."""
import re, sys
PATTERNS = {
    "google key": r"AIza[0-9A-Za-z_\-]{30,}", "groq key": r"gsk_[0-9A-Za-z]{20,}", "openai-style key": r"\bsk-[A-Za-z0-9_\-]{20,}",
    "github token": r"\bgh[pousr]_[A-Za-z0-9]{30,}", "private key": r"-----BEGIN [A-Z ]*PRIVATE KEY", "aws key": r"AKIA[0-9A-Z]{16}",
    "jwt": r"eyJ[A-Za-z0-9_\-]{20,}\.[A-Za-z0-9_\-]{20,}", "db url with password": r"postgres(?:ql)?(?:\+\w+)?://[^\s:/]+:[^\s@]+@",
    "key assignment": r"(?i)(?:api_key|secret|password|token)\w*\s*[=:]\s*['\"]?[A-Za-z0-9_\-]{24,}",
}
ALLOW = ["user:password@host"]
sys.stdin.reconfigure(errors="replace")  # binary blobs (fonts, images) must not stop the scan
hits = []
for n, line in enumerate(sys.stdin, 1):
    if line.startswith("-") or any(a in line for a in ALLOW):
        continue
    for name, p in PATTERNS.items():
        if re.search(p, line):
            hits.append(f"line {n}: {name}")  # never print the value itself
print("\n".join(hits) or "secret scan: clean")
sys.exit(1 if hits else 0)
