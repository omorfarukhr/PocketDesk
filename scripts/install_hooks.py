"""Install Git pre-commit hook to run zero-leak verification automatically."""

from __future__ import annotations

import stat
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
HOOK_PATH = REPO_ROOT / ".git" / "hooks" / "pre-commit"

HOOK_SCRIPT = """#!/bin/sh
python scripts/check_leaks.py --staged
if [ $? -ne 0 ]; then
  echo "Commit aborted by PocketDesk zero-leak pre-commit hook."
  exit 1
fi
"""


def main() -> int:
    if not (REPO_ROOT / ".git").exists():
        print("No .git directory found. Run 'git init' first.")
        return 1
    HOOK_PATH.parent.mkdir(parents=True, exist_ok=True)
    HOOK_PATH.write_text(HOOK_SCRIPT, encoding="utf-8", newline="\n")
    mode = HOOK_PATH.stat().st_mode
    HOOK_PATH.chmod(mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    print(f"Installed pre-commit leak-check hook at {HOOK_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
