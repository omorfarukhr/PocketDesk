"""Verify zero IP addresses, MAC addresses, user paths, or secrets exist in the repository."""

from __future__ import annotations

from scripts.check_leaks import scan_repo


def test_zero_leaks_in_repo() -> None:
    findings = scan_repo(staged_only=False)
    assert findings == [], f"Sensitive patterns detected: {findings}"
