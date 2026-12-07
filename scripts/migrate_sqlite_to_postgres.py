"""Перенос данных CinePick из SQLite в PostgreSQL.

Кэш (`api_cache`) не переносим: он наполняется заново и занимает почти
всё место. Остальные таблицы копируются в порядке зависимостей.

    .venv/bin/python scripts/migrate_sqlite_to_postgres.py \
        --source sqlite:///data/cinepick.db \
        --target postgresql+psycopg://cinepick:***@db.example.com:5432/cinepick

Целевую схему создаём сами (create_all), если база пустая. Если в ней уже
есть таблицы — скрипт откажется писать без --force.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from sqlalchemy import create_engine, func, insert, inspect, select  # noqa: E402

from app import models  # noqa: E402,F401  (регистрирует маппинги)
from app.db import Base  # noqa: E402

SKIP = {"api_cache"}
BATCH = 500


def main() -> int:
    parser = argparse.ArgumentParser(description="SQLite → PostgreSQL")
    parser.add_argument("--source", required=True, help="sqlite:///path/to/cinepick.db")
    parser.add_argument(
        "--target",
        default=os.environ.get("DATABASE_URL", ""),
        help="postgresql+psycopg://… (по умолчанию DATABASE_URL)",
    )
    parser.add_argument("--force", action="store_true", help="писать в непустую базу")
    parser.add_argument(
        "--create-schema",
        action="store_true",
        help="создать схему из метаданных, если база пустая (обычно сначала Alembic)",
    )
    args = parser.parse_args()
    if not args.target:
        print("не задан --target и пуст DATABASE_URL")
        return 2

    source = create_engine(args.source, future=True)
    target = create_engine(args.target, future=True)
    tables = [table for table in Base.metadata.sorted_tables if table.name not in SKIP]
    if not tables:  # pragma: no cover - защита от пустых метаданных
        print("нет таблиц для переноса")
        return 2

    existing = set(inspect(target).get_table_names())
    if not existing:
        if not args.create_schema:
            print("целевая база пустая: сначала примените миграции Alembic")
            print("(docker compose run --rm api python -c \"from app.db import init_db; init_db()\")")
            print("или повторите с --create-schema")
            return 2
        print("целевая база пустая: создаю схему (create_all)")
        Base.metadata.create_all(target)
    else:
        missing = {table.name for table in tables} - existing
        if missing:
            print(f"в целевой базе нет таблиц: {sorted(missing)}")
            print("сначала поднимите api, чтобы прошли миграции Alembic")
            return 2

    with target.begin() as connection:
        counts = {
            table.name: int(
                connection.execute(select(func.count()).select_from(table)).scalar() or 0
            )
            for table in tables
        }
    filled = {name: count for name, count in counts.items() if count}
    if filled and not args.force:
        print(f"в целевой базе уже есть данные: {filled}")
        print("повторите с --force, если это ожидаемо (строки добавятся поверх)")
        return 2

    total = 0
    expected: dict[str, int] = {}
    with source.connect() as src:
        for table in tables:
            rows = [dict(row) for row in src.execute(select(table)).mappings()]
            if not rows:
                print(f"{table.name:<20} пусто")
                continue
            for start in range(0, len(rows), BATCH):
                with target.begin() as dst:
                    dst.execute(insert(table), rows[start : start + BATCH])
            expected[table.name] = len(rows)
            print(f"{table.name:<20} {len(rows)}")
            total += len(rows)

    problems: list[str] = []
    with target.connect() as connection:
        for table in tables:
            if table.name not in expected:
                continue
            copied = int(
                connection.execute(select(func.count()).select_from(table)).scalar() or 0
            )
            if copied < expected[table.name]:
                problems.append(f"{table.name}: {copied} < {expected[table.name]}")
    print(f"готово: {total} строк")
    if problems:
        print("расхождения:", problems)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
