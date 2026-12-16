from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from ..schemas import CatalogPage
from ..services import catalog as service

router = APIRouter(prefix="/api/catalog", tags=["catalog"])


@router.get("/{kind}", response_model=CatalogPage)
def catalog(
    kind: str,
    offset: int = Query(0, ge=0),
    limit: int = Query(42, ge=1, le=84),
) -> CatalogPage:
    """Популярное по категории: movies, series, cartoons, anime.

    Пул собирается из TMDb раз в сутки; в ответ попадают только тайтлы,
    которых нет в медиатеке и которые уже вышли.
    """
    if kind not in service.KINDS:
        raise HTTPException(status_code=404, detail="неизвестный раздел каталога")
    return CatalogPage(**service.page(kind, offset, limit))
