from __future__ import annotations

from dataclasses import dataclass

ACTIVE_REQUEST_STATES = {"requested", "searching", "downloading", "upgrading"}
TOP3_ELIGIBLE = {
    "in_library",
    "imported",
    "failed",
    "library_low_quality",
    "requestable",
    "quality_unknown",
    "upcoming",
}


@dataclass
class StatusDecision:
    status: str
    action: str
    warning: str | None = None


def _request_decision(request_state: str | None, in_library: bool) -> StatusDecision | None:
    if request_state in ("requested", "searching"):
        return StatusDecision("requested", "watch_status")
    if request_state == "downloading":
        return StatusDecision("downloading", "watch_status")
    if request_state == "upgrading":
        # Файл уже есть, но ниже запрошенного качества: заявка не выполнена,
        # пока Radarr не поднимет разрешение.
        return StatusDecision(
            "library_low_quality",
            "watch_status",
            "скачано ниже запрошенного — ищем лучшее качество",
        )
    if request_state == "failed":
        if in_library:
            return StatusDecision(
                "in_library", "play", "последняя загрузка не удалась"
            )
        return StatusDecision(
            "failed", "request", "загрузка не удалась — попробуйте ещё раз"
        )
    if request_state == "available":
        if in_library:
            return StatusDecision("in_library", "play")
        # файл уже импортирован, но Jellyfin ещё не просканировал библиотеку
        return StatusDecision(
            "imported",
            "none",
            "скачано, Jellyfin ещё не видит — обновите библиотеку",
        )
    return None


def decide_status(
    *,
    in_library: bool,
    library_quality_ok: bool | None = None,
    request_state: str | None = None,
    release_status: str = "unknown",
    preflight: str = "not_checked",
    released_only: bool = True,
) -> StatusDecision:
    """Map preflight facts to the card status/action (FR-5).

    preflight: ok | no_release | unavailable | not_checked
    release_status: released | upcoming | unknown
    """
    by_request = _request_decision(request_state, in_library)
    if by_request:
        return by_request

    if in_library:
        if library_quality_ok is False:
            return StatusDecision("library_low_quality", "request_upgrade")
        if library_quality_ok is None:
            return StatusDecision("in_library", "play", "качество в библиотеке не определено")
        return StatusDecision("in_library", "play")

    if release_status == "upcoming":
        if released_only:
            return StatusDecision("upcoming", "none")
        return StatusDecision("upcoming", "remind")

    if preflight == "ok":
        return StatusDecision("requestable", "request")

    if preflight == "unavailable":
        return StatusDecision(
            "quality_unknown", "request", "Проверка недоступна — статус релиза не подтверждён"
        )

    if preflight == "not_checked":
        return StatusDecision(
            "quality_unknown", "request", "Проверка не выполнялась (бюджет preflight)"
        )

    if preflight == "no_release":
        if release_status == "unknown":
            return StatusDecision(
                "quality_unknown", "request", "Статус релиза неизвестен"
            )
        return StatusDecision("no_release", "none")

    # defensive: unknown preflight value is never treated as "no release"
    return StatusDecision("quality_unknown", "request", "Неизвестное состояние проверки")


def is_top3_eligible(status: str, released_only: bool = True) -> bool:
    if status == "upcoming" and released_only:
        return False
    return status in TOP3_ELIGIBLE


def request_state_of(status: str) -> str | None:
    return {
        "requested": "requested",
        "downloading": "downloading",
    }.get(status)
