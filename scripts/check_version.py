#!/usr/bin/env python3
"""Проверить, что версия продублирована во всех файлах выпуска."""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
version = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
errors: list[str] = []

pyproject = (ROOT / "backend/pyproject.toml").read_text(encoding="utf-8")
match = re.search(r'^version\s*=\s*"([^"]+)"', pyproject, re.MULTILINE)
if not match or match.group(1) != version:
    errors.append(f"backend/pyproject.toml: {match.group(1) if match else 'нет version'}")

package = json.loads((ROOT / "frontend/package.json").read_text(encoding="utf-8"))
if package.get("version") != version:
    errors.append(f"frontend/package.json: {package.get('version')}")

lock = json.loads((ROOT / "frontend/package-lock.json").read_text(encoding="utf-8"))
if lock.get("version") != version:
    errors.append(f"frontend/package-lock.json: {lock.get('version')}")
lock_root = (lock.get("packages") or {}).get("", {})
if lock_root.get("version") not in (None, version):
    errors.append(f"frontend/package-lock.json packages['']: {lock_root.get('version')}")

if errors:
    print(f"VERSION={version}; расхождения:")
    for item in errors:
        print(f"  - {item}")
    sys.exit(1)
print(f"версия {version}: все файлы совпадают")
