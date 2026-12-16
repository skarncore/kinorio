"""Разовый догоняющий поиск по открытым заявкам.

Нужен, когда релиз появился позже заявки — например, после подключения
нового индексатора, — а RSS старый каталог не ищет. Запускается внутри
контейнера API, чтобы использовать ту же базу и настройки:

    docker exec -it cinepick-api python -m app.backfill --dry-run
    docker exec -it cinepick-api python -m app.backfill --limit 11 --delay 12

Каждый тайтл проходит preflight с `force=True` (кэш обходится) и, если
появился релиз, уходит в авто-поиск: конкретный релиз берётся через
`POST /api/v3/release`, fallback — через `auto_search_fallback_hours`.
"""

from __future__ import annotations

import argparse
import logging
import random
import time
from typing import Any

from sqlalchemy import select

from .db import session_scope
from .models import MediaRequest, Title

log = logging.getLogger(__name__)

OPEN_STATES = ("requested", "searching")


def targets(limit: int | None = None) -> list[dict[str, Any]]:
    """Открытые заявки, по которым ещё нет файла."""
    with session_scope() as db:
        rows = db.execute(
            select(MediaRequest, Title)
            .join(Title, MediaRequest.title_id == Title.id)
            .where(
                MediaRequest.status.in_(OPEN_STATES),
                MediaRequest.target.in_(("radarr", "sonarr")),
            )
            .order_by(MediaRequest.created_at)
        ).all()
    items: list[dict[str, Any]] = []
    for request, title in rows:
        items.append(
            {
                "request_id": request.id,
                "status": request.status,
                "target": request.target,
                "media_type": title.media_type,
                "tmdb_id": int(title.tmdb_id),
                "title": title.title,
                "original_title": title.original_title,
                "year": title.year,
                "created_at": request.created_at,
            }
        )
        if limit and len(items) >= limit:
            break
    return items


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Догоняющий поиск по открытым заявкам")
    parser.add_argument("--limit", type=int, default=0, help="сколько заявок взять (0 — все)")
    parser.add_argument(
        "--delay",
        type=float,
        default=12.0,
        help="пауза между тайтлами, секунды (10–15 безопасно для индексаторов)",
    )
    parser.add_argument(
        "--final-wait",
        type=float,
        default=30.0,
        help="сколько ждать фоновые схваты после последнего тайтла",
    )
    parser.add_argument("--dry-run", action="store_true", help="только показать список")
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    items = targets(args.limit or None)
    print(f"открытых заявок: {len(items)}")
    if not items:
        return 0

    from .services.release_checks import check_title

    done = 0
    for index, item in enumerate(items, 1):
        print(
            f"{index}/{len(items)}. {item['title']} "
            f"({item['media_type']}, {item['target']}, {item['status']})"
        )
        if args.dry_run:
            continue
        if index > 1 and args.delay > 0:
            time.sleep(random.uniform(args.delay * 0.8, args.delay * 1.2))
        try:
            outcome = check_title(
                media_type=item["media_type"],
                tmdb_id=item["tmdb_id"],
                title=item["title"],
                original_title=item["original_title"],
                year=item["year"],
                force=True,
            )
        except Exception as exc:  # сеть/индексатор — идём к следующему
            log.warning("backfill failed for %s: %s", item["title"], exc)
            print(f"   ошибка: {exc}")
            continue
        state = (outcome or {}).get("state") or "?"
        chosen = str((outcome or {}).get("title") or "—")[:70]
        print(f"   preflight: {state} | {chosen}")
        done += 1

    if not args.dry_run and args.final_wait > 0:
        time.sleep(args.final_wait)
    print(f"проверено: {done}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
