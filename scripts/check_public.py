#!/usr/bin/env python3
"""Проверка публичного дерева на чувствительные данные.

Не содержит имён трекеров: полная проверка выполняется приватным
`publish_public.py` перед публикацией. Этот скрипт запускается в CI
публичного репозитория.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

FORBIDDEN_FILES = {
    "AGENTS.md",
    ".env",
    "docs/DECISIONS.md",
    "docs/SESSION-STATE.md",
    "docs/AUDIT-REQUESTS.md",
    "docs/RUTRACKER-KINOZAL-PROXY.md",
    "android/cinepick-tv/debug.keystore",
    "android/cinepick-tv/version.json",
}
FORBIDDEN_PREFIXES = (
    "infra/",
    "patches/",
    "presentation/",
    "data/",
    "android/cinepick-tv/build/",
    "android/cinepick-tv/out/",
)
FORBIDDEN_SUFFIXES = (".apk", ".idsig", ".keystore", ".db", ".db-wal", ".db-shm")

PRIVATE_IP = re.compile(
    r"\b(?:"
    r"192\.168\.\d{1,3}\.\d{1,3}|"
    r"172\.(?:1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3}|"
    r"10\.(?!0\.0\.)\d{1,3}\.\d{1,3}\.\d{1,3}"
    r")\b"
)
INTERNAL = re.compile(r"cinepick\.home\.arpa|example-nas|example-user")
SECRETS = re.compile(
    r"gh[pousr]_[A-Za-z0-9]{20,}|"
    r"github_pat_[A-Za-z0-9_]{20,}|"
    r"sk-[A-Za-z0-9]{20,}|"
    r"AKIA[0-9A-Z]{16}|"
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----"
)
IPTV_PROVIDER = re.compile(
    r"iptv-host-a|iptv-host-b|tv-[0-9a-f]{10,}|185\.23\.80\.23",
    re.IGNORECASE,
)


def tracked() -> list[Path]:
    try:
        raw = subprocess.check_output(["git", "ls-files", "-z"], cwd=ROOT)
        return [ROOT / item for item in raw.decode().split("\0") if item]
    except Exception:
        return [p for p in ROOT.rglob("*") if p.is_file() and ".git" not in p.parts]


def main() -> int:
    problems: list[str] = []
    for path in tracked():
        rel = path.relative_to(ROOT).as_posix()
        if rel == "scripts/check_public.py":
            continue
        if rel in FORBIDDEN_FILES or rel.startswith(FORBIDDEN_PREFIXES) or rel.endswith(FORBIDDEN_SUFFIXES):
            problems.append(f"{rel}: forbidden file")
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        for number, line in enumerate(text.splitlines(), 1):
            for label, pattern in (
                ("private IP", PRIVATE_IP),
                ("internal host", INTERNAL),
                ("secret", SECRETS),
                ("IPTV provider", IPTV_PROVIDER),
            ):
                match = pattern.search(line)
                if match:
                    problems.append(f"{rel}:{number}: {label}: {match.group(0)}")
    if problems:
        print("public safety check failed:")
        for item in problems:
            print(" ", item)
        return 1
    print(f"public safety check: ok ({len(tracked())} files)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
