"""Имена жанров TMDb: у фильмов и сериалов разные id.

Телевизионные id переводим в киношные, где есть соответствие — иначе на
карточках появляется «НФ и Фэнтези» вместо «фантастика». Результат
держим в памяти на 5 минут: сами списки жанров уже кешируются в SQLite.
"""

from __future__ import annotations

import time
from typing import Any

from .tmdb import TV_TO_MOVIE_GENRE, tmdb

_TTL = 300.0
_cache: dict[str, Any] = {"at": 0.0, "value": {}}


def names(client=None) -> dict[int, str]:
    now = time.time()
    cached = _cache.get("value") or {}
    if cached and now - float(_cache.get("at") or 0) < _TTL:
        return cached

    client = client or tmdb()
    movie: dict[int, str] = {}
    try:
        for item in client.genres():
            movie[int(item.get("id") or 0)] = str(item.get("name") or "")
    except Exception:
        pass
    result = dict(movie)
    try:
        for item in client.tv_genres():
            tv_id = int(item.get("id") or 0)
            target = TV_TO_MOVIE_GENRE.get(tv_id, tv_id)
            result[tv_id] = movie.get(target) or str(item.get("name") or "")
    except Exception:
        pass
    result = {key: value for key, value in result.items() if key and value}
    _cache["at"] = now
    _cache["value"] = result
    return result


def for_ids(genre_ids: list[Any], limit: int = 3) -> list[str]:
    mapping = names()
    result: list[str] = []
    for value in genre_ids or []:
        try:
            key = int(value)
        except (TypeError, ValueError):
            continue
        name = mapping.get(key)
        if name and name not in result:
            result.append(name)
        if len(result) >= limit:
            break
    return result
