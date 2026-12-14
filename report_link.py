"""Check that a public report page serves the expected edition before it is announced."""

from __future__ import annotations

import os
import time

import requests


def is_local_url(url: str) -> bool:
    lowered = url.lower()
    return (
        "localhost" in lowered
        or "127.0.0.1" in lowered
        or "::1" in lowered
        or lowered.startswith("file:")
    )


def verify_public_report_link(link_url: str, *, label: str = "report", attempts: int = 5,
                              delay_seconds: int = 4, expected_marker: str = "") -> None:
    if os.getenv("REQUIRE_REPORT_LINK_OK", "true").strip().lower() in {"0", "false", "no", "off"}:
        return
    if is_local_url(link_url):
        return
    last_error = ""
    for attempt in range(1, attempts + 1):
        try:
            response = requests.get(link_url, timeout=15, allow_redirects=True)
            if response.status_code == 200 and (not expected_marker or expected_marker in response.text):
                print(f"{label} link verified: {response.status_code} {link_url}")
                return
            last_error = "stale or missing edition" if response.status_code == 200 else f"HTTP {response.status_code}"
        except Exception as exc:
            last_error = str(exc)
        if attempt < attempts:
            time.sleep(delay_seconds)
    raise RuntimeError(f"{label} link check failed before delivery: {last_error} ({link_url})")
