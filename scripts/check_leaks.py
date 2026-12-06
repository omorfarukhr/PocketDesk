"""Zero-leak scanner to ensure no IPs, MAC addresses, user paths, or secrets are committed."""

from __future__ import annotations

import ipaddress
import os
import re
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

SKIP_DIRS = {
    ".git",
    ".venv",
    "venv",
    "__pycache__",
    "node_modules",
    ".pytest_cache",
    ".ruff_cache",
    "dist",
    "build",
}

TEXT_EXTENSIONS = {
    ".py",
    ".js",
    ".mjs",
    ".ts",
    ".html",
    ".css",
    ".json",
    ".webmanifest",
    ".md",
    ".txt",
    ".yml",
    ".yaml",
    ".toml",
    ".ps1",
    ".sh",
    ".bat",
    ".cmd",
    ".example",
    ".kt",
    ".kts",
    ".xml",
    ".properties",
    ".pro",
}

FORBIDDEN_FILENAMES = {
    ".env",
    "devices.json",
    "pairing.json",
    "credentials.json",
    "cert.pem",
    "audit.log",
}

FORBIDDEN_EXTENSIONS = {".pem", ".key", ".crt", ".p12", ".pfx", ".log", ".jsonl", ".db", ".sqlite", ".sqlite3"}

SAFE_IPS = {
    "127.0.0.1",
    "0.0.0.0",
    "255.255.255.0",
    "255.255.255.255",
}

MAC_RE = re.compile(r"\b(?:[0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}\b")
IPV4_RE = re.compile(r"(?<![\d.])(\d{1,3}(?:\.\d{1,3}){3})(?![\d.])")
USER_PATH_RE = re.compile(r"(?:[A-Za-z]:[\\/]+Users[\\/]+(?!<)([A-Za-z0-9._-]+)|/Users/(?!<)([A-Za-z0-9._-]+)|/home/(?!<)([A-Za-z0-9._-]+))")
PRIVATE_KEY_RE = re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----")
TOKEN_RE = re.compile(
    r"(?:"
    r"ghp_[A-Za-z0-9]{20,}"
    r"|github_pat_[A-Za-z0-9_]{20,}"
    r"|gho_[A-Za-z0-9]{20,}"
    r"|AIza[0-9A-Za-z\-_]{30,}"
    r"|eyJ[A-Za-z0-9_-]{15,}\.eyJ[A-Za-z0-9_-]{15,}\.[A-Za-z0-9_-]{10,}"
    r"|CLOUDFLARED_TUNNEL_TOKEN\s*=\s*[A-Za-z0-9._=-]{12,}"
    r")"
)


def is_safe_ip(ip_str: str) -> bool:
    if ip_str in SAFE_IPS:
        return True
    try:
        addr = ipaddress.IPv4Address(ip_str)
    except ValueError:
        return True  # Not a valid IPv4 address (e.g. version string)
    # Allow RFC 5737 TEST-NET ranges for documentation if ever used
    test_nets = (
        ipaddress.IPv4Network("192.0.2.0/24"),
        ipaddress.IPv4Network("198.51.100.0/24"),
        ipaddress.IPv4Network("203.0.113.0/24"),
    )
    return any(addr in net for net in test_nets)


def collect_files(staged_only: bool = False) -> list[Path]:
    if staged_only:
        res = subprocess.run(
            ["git", "diff", "--cached", "--name-only", "--diff-filter=ACM"],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        if res.returncode == 0:
            return [REPO_ROOT / line.strip() for line in res.stdout.splitlines() if line.strip()]

    if (REPO_ROOT / ".git").exists():
        res = subprocess.run(
            ["git", "ls-files", "--cached", "--others", "--exclude-standard"],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        if res.returncode == 0:
            return [REPO_ROOT / line.strip() for line in res.stdout.splitlines() if line.strip()]

    files: list[Path] = []
    for root, dirs, filenames in os.walk(REPO_ROOT):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for fname in filenames:
            files.append(Path(root) / fname)
    return files


def scan_repo(staged_only: bool = False) -> list[str]:
    findings: list[str] = []
    self_path = Path(__file__).resolve()

    for path in collect_files(staged_only=staged_only):
        if not path.is_file():
            continue
        rel = path.relative_to(REPO_ROOT)

        if path.name in FORBIDDEN_FILENAMES or (path.name.startswith(".env.") and path.name != ".env.example"):
            findings.append(f"[FORBIDDEN FILE] {rel}")
            continue
        if path.suffix.lower() in FORBIDDEN_EXTENSIONS:
            findings.append(f"[FORBIDDEN EXT] {rel}")
            continue

        if path.resolve() == self_path:
            continue

        if path.suffix.lower() not in TEXT_EXTENSIONS and path.name not in {".gitignore", ".env.example"}:
            continue

        try:
            content = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue

        for lineno, line in enumerate(content.splitlines(), start=1):
            if MAC_RE.search(line):
                findings.append(f"[MAC ADDRESS] {rel}:{lineno}")
            for match in IPV4_RE.finditer(line):
                ip_val = match.group(1)
                if not is_safe_ip(ip_val):
                    findings.append(f"[IP ADDRESS {ip_val}] {rel}:{lineno}")
            if USER_PATH_RE.search(line):
                findings.append(f"[USER PROFILE PATH] {rel}:{lineno}")
            if PRIVATE_KEY_RE.search(line):
                findings.append(f"[PRIVATE KEY] {rel}:{lineno}")
            if TOKEN_RE.search(line):
                findings.append(f"[SECRET/TOKEN] {rel}:{lineno}")

    return findings


def main() -> int:
    staged_only = "--staged" in sys.argv
    findings = scan_repo(staged_only=staged_only)
    if findings:
        print("LEAK CHECK FAILED! Potential sensitive data found:")
        for item in findings:
            print("  -", item)
        return 1
    print("LEAK CHECK PASSED: 0 IPs, MAC addresses, user paths, or secrets detected.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
