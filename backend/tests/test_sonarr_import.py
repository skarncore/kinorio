from __future__ import annotations

from app.services import sonarr_import


class FakeSonarr:
    enabled = True

    def __init__(self, queue: list[dict], candidates: list[dict]) -> None:
        self.records = queue
        self.candidates = candidates
        self.imported: list[list[dict]] = []

    def queue(self):
        return self.records

    def manual_import_candidates(self, _folder: str, _series_id: int):
        return self.candidates

    def manual_import(self, files):
        self.imported.append(files)
        return {}


def _record(**overrides):
    record = {
        "id": 1,
        "status": "completed",
        "trackedDownloadState": "importBlocked",
        "trackedDownloadStatus": "warning",
        "title": "Spelskandalen.S01.2022.WEB-DL.1080p.ExKinoRay",
        "outputPath": "/media/.downloads/Spelskandalen.S01.2022.WEB-DL.1080p.ExKinoRay",
        "downloadId": "392E0DF6BCB0",
        "seriesId": 20,
    }
    record.update(overrides)
    return record


def _candidate():
    return {
        "path": "/media/.downloads/Spelskandalen.S01/E01.mkv",
        "series": {"id": 20},
        "episodes": [{"id": 551}, {"id": 552}],
        "quality": {"quality": {"name": "WEBDL-1080p"}},
        "languages": [{"id": 2, "name": "Russian"}],
        "releaseGroup": "ExKinoRay",
    }


def setup_function(_func):
    from app.cache import cache

    cache.invalidate_service("sonarr-import")


def test_imports_blocked_pack_with_explicit_ids():
    client = FakeSonarr([_record()], [_candidate()])

    assert sonarr_import.import_blocked(arr=client) == 1
    files = client.imported[0]
    assert files[0]["seriesId"] == 20
    assert files[0]["episodeIds"] == [551, 552]
    assert files[0]["downloadId"] == "392E0DF6BCB0"


def test_skips_non_blocked_states():
    client = FakeSonarr([_record(trackedDownloadState="downloading")], [_candidate()])

    assert sonarr_import.import_blocked(arr=client) == 0
    assert client.imported == []


def test_skips_candidates_without_episodes():
    candidate = _candidate()
    candidate["episodes"] = []
    client = FakeSonarr([_record()], [candidate])

    assert sonarr_import.import_blocked(arr=client) == 0
    assert client.imported == []


def test_does_not_repeat_for_same_download():
    client = FakeSonarr([_record()], [_candidate()])

    assert sonarr_import.import_blocked(arr=client) == 1
    assert sonarr_import.import_blocked(arr=client) == 0
    assert len(client.imported) == 1


class GuardedSonarr(FakeSonarr):
    def __init__(self, queue, candidates, episodes) -> None:
        super().__init__(queue, candidates)
        self.episode_rows = episodes
        self.removed: list[tuple[int, bool]] = []
        self.searched: list[list[int]] = []

    def quality_profile(self, _profile_id: int):
        return {
            "items": [
                {"quality": {"name": "SDTV"}, "allowed": False},
                {"quality": {"name": "Unknown"}, "allowed": False},
                {
                    "items": [
                        {"quality": {"name": "WEBRip-1080p"}, "allowed": True},
                    ],
                    "allowed": True,
                },
                {"quality": {"name": "Bluray-1080p"}, "allowed": True},
            ]
        }

    def episodes(self, _series_id: int, *, include_files: bool = False):
        return self.episode_rows

    def remove_queue(self, record_id: int, *, blocklist: bool = True) -> None:
        self.removed.append((record_id, blocklist))

    def search_episodes(self, episode_ids: list[int]) -> None:
        self.searched.append(episode_ids)


def _existing_episode(episode_id: int, quality: str) -> dict:
    return {
        "id": episode_id,
        "hasFile": True,
        "episodeFile": {"quality": {"quality": {"name": quality}}},
    }


def test_skips_blocked_downgrade_instead_of_replacing_1080p():
    """Блокированная SDTV-подделка не должна заменить уже импортированный 1080p."""
    candidate = _candidate()
    candidate["quality"] = {"quality": {"name": "SDTV"}}
    candidate["episodes"] = [{"id": 551}, {"id": 552}]
    record = _record(series={"id": 20, "qualityProfileId": 9})
    episodes = [
        _existing_episode(551, "WEBRip-1080p"),
        _existing_episode(552, "WEBRip-1080p"),
    ]
    client = GuardedSonarr([record], [candidate], episodes)

    assert sonarr_import.import_blocked(arr=client) == 0
    assert client.imported == []
    assert client.removed == [(1, True)]
    assert client.searched == []


def test_skips_allowed_but_lower_than_existing_episode():
    candidate = _candidate()
    candidate["quality"] = {"quality": {"name": "WEBRip-1080p"}}
    record = _record(series={"id": 20, "qualityProfileId": 9})
    episodes = [
        _existing_episode(551, "Bluray-1080p"),
        _existing_episode(552, "Bluray-1080p"),
    ]
    client = GuardedSonarr([record], [candidate], episodes)

    assert sonarr_import.import_blocked(arr=client) == 0
    assert client.imported == []
    assert client.removed == [(1, True)]


def test_searches_missing_episode_after_skipping_bad_quality():
    candidate = _candidate()
    candidate["quality"] = {"quality": {"name": "SDTV"}}
    candidate["episodes"] = [{"id": 551}, {"id": 552}]
    record = _record(series={"id": 20, "qualityProfileId": 9})
    episodes = [_existing_episode(551, "WEBRip-1080p")]
    client = GuardedSonarr([record], [candidate], episodes)

    assert sonarr_import.import_blocked(arr=client) == 0
    assert client.imported == []
    assert client.searched == [[552]]


def test_partial_guard_drops_non_upgrades_and_keeps_missing_episode():
    """Пак Frisco King S01E01-E03: E01-E02 уже WEBDL-1080p, импортируем E03."""
    client = GuardedSonarr([], [], [
        _existing_episode(551, "Bluray-1080p"),
        _existing_episode(552, "Bluray-1080p"),
    ])
    record = _record(series={"id": 20, "qualityProfileId": 9})

    def files():
        return [
            {
                "path": "/downloads/E01.mkv",
                "quality": {"quality": {"name": "WEBRip-1080p"}},
                "episodeIds": [551],
            },
            {
                "path": "/downloads/E02.mkv",
                "quality": {"quality": {"name": "WEBRip-1080p"}},
                "episodeIds": [552],
            },
            {
                "path": "/downloads/E03.mkv",
                "quality": {"quality": {"name": "WEBRip-1080p"}},
                "episodeIds": [553],
            },
        ]

    strict = files()
    reason, _ = sonarr_import._quality_guard(client, record, strict)
    assert reason and "не лучше уже импортированного" in reason
    assert len(strict) == 3

    partial = files()
    reason, _ = sonarr_import._quality_guard(client, record, partial, partial=True)
    assert reason is None
    assert [item["episodeIds"] for item in partial] == [[553]]
