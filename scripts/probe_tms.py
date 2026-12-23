"""Phase 0 sandbox probe: records real TMS request/response shapes.

Usage (key never committed):
    set TMS_API_KEY=<key from POST /v1/sandbox/tenants>
    py scripts/probe_tms.py

Writes docs/tms_findings.md. No customer data involved.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request

BASE = os.environ.get("TMS_BASE_URL", "https://d2fx6o52qv8n2b.cloudfront.net")
KEY = os.environ.get("TMS_API_KEY", "")


def call(method: str, path: str, body: dict | None = None) -> tuple[int, dict, str]:
    headers = {"Content-Type": "application/json"}
    if KEY:
        headers["Authorization"] = f"Bearer {KEY}"
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.status, dict(resp.headers), resp.read()[:4000].decode()
    except urllib.error.HTTPError as exc:
        return exc.code, dict(exc.headers), exc.read()[:2000].decode()


def main() -> None:
    lines = ["# TMS findings (recorded from the live sandbox)", ""]
    for method, path, body in [
        ("GET", "/v1/ndr?status=open&page=1&per_page=2", None),
        ("GET", "/v1/ndr?awb=DLV734C100000", None),
        ("GET", "/v1/shipments/DLV734C100000", None),
        ("GET", "/v1/pincodes/110001", None),
        ("GET", "/v1/pincodes/999999", None),
    ]:
        status, headers, text = call(method, path, body)
        interesting = {
            k: v for k, v in headers.items() if "rat" in k.lower() or "limit" in k.lower()
        }
        lines += [f"## {method} {path} -> {status}", f"Rate headers: {interesting}", "```json", text, "```", ""]
    with open("docs/tms_findings.md", "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines))
    print("wrote docs/tms_findings.md")


if __name__ == "__main__":
    main()
