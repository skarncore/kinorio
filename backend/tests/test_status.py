from __future__ import annotations

from app.status import decide_status, is_top3_eligible


def test_in_library_ok_is_play():
    decision = decide_status(in_library=True, library_quality_ok=True, preflight="ok")
    assert (decision.status, decision.action) == ("in_library", "play")


def test_in_library_low_quality_is_upgrade():
    decision = decide_status(in_library=True, library_quality_ok=False)
    assert (decision.status, decision.action) == ("library_low_quality", "request_upgrade")


def test_in_library_unknown_quality_plays_with_warning():
    decision = decide_status(in_library=True, library_quality_ok=None)
    assert (decision.status, decision.action) == ("in_library", "play")
    assert decision.warning


def test_request_states_are_watch():
    assert decide_status(in_library=False, request_state="requested").action == "watch_status"
    assert decide_status(in_library=False, request_state="downloading").status == "downloading"


def test_upcoming_respects_released_only():
    hidden = decide_status(in_library=False, release_status="upcoming", preflight="no_release")
    assert (hidden.status, hidden.action) == ("upcoming", "none")
    shown = decide_status(
        in_library=False, release_status="upcoming", preflight="no_release", released_only=False
    )
    assert (shown.status, shown.action) == ("upcoming", "remind")


def test_requestable_when_preflight_ok():
    decision = decide_status(in_library=False, release_status="released", preflight="ok")
    assert (decision.status, decision.action) == ("requestable", "request")


def test_unavailable_is_not_no_release():
    decision = decide_status(in_library=False, release_status="released", preflight="unavailable")
    assert decision.status == "quality_unknown"
    assert decision.action == "request"
    assert "недоступна" in (decision.warning or "").lower()


def test_no_release():
    decision = decide_status(in_library=False, release_status="released", preflight="no_release")
    assert (decision.status, decision.action) == ("no_release", "none")


def test_unknown_release_status_is_not_no_release():
    decision = decide_status(
        in_library=False, release_status="unknown", preflight="no_release"
    )
    assert (decision.status, decision.action) == ("quality_unknown", "request")


def test_top3_eligibility():
    assert is_top3_eligible("in_library")
    assert is_top3_eligible("requestable")
    assert is_top3_eligible("quality_unknown")
    assert not is_top3_eligible("no_release")
    assert not is_top3_eligible("upcoming", released_only=True)
    assert is_top3_eligible("upcoming", released_only=False)


def test_available_without_library_item_is_imported():
    """Файл импортирован, но Jellyfin ещё не просканировал библиотеку."""
    decision = decide_status(
        in_library=False, request_state="available", preflight="ok"
    )
    assert decision.status == "imported"
    assert decision.action == "none"
    assert decision.warning and "Jellyfin" in decision.warning


def test_available_in_library_can_play():
    decision = decide_status(
        in_library=True, request_state="available", preflight="ok"
    )
    assert decision.status == "in_library"
    assert decision.action == "play"


def test_failed_without_library_can_be_requested_again():
    decision = decide_status(
        in_library=False, request_state="failed", preflight="ok"
    )
    assert decision.status == "failed"
    assert decision.action == "request"
    assert decision.warning


def test_failed_with_library_still_plays_existing_file():
    decision = decide_status(
        in_library=True, request_state="failed", preflight="ok"
    )
    assert decision.status == "in_library"
    assert decision.action == "play"
    assert decision.warning and "не удалась" in decision.warning
