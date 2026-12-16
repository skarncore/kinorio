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
