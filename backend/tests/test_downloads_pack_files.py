from __future__ import annotations

import pytest

from app.services import downloads


@pytest.fixture(autouse=True)
def _clear_files_cache():
    downloads._FILES_CACHE.clear()
    yield
    downloads._FILES_CACHE.clear()


class FakeQbittorrent:
    def __init__(self, files: list[dict]) -> None:
        self.enabled = True
        self._files = files
        self.calls: list[str] = []

    def torrents(self) -> dict:
        return {
            "6b8d0fd5": {
                "hash": "6b8d0fd5",
                "state": "uploading",
                "progress": 1.0,
                "completed": 15869218547,
                "size": 15869218547,
                "dlspeed": 0,
                "eta": 0,
            }
        }

    def files(self, torrent_hash: str) -> list[dict]:
        self.calls.append(torrent_hash)
        return self._files


SEASON_PACK_FILES = [
    {
        "name": "Pack/The.Rings.of.Power.S03E01.1080p.WEB-DL.mkv",
        "size": 4571900350,
        "progress": 1.0,
    },
    {
        "name": "Pack/The.Rings.of.Power.S03E02.1080p.WEB-DL.mkv",
        "size": 4403275911,
        "progress": 1.0,
    },
    {
        "name": "Pack/The.Rings.of.Power.S03E03.1080p.WEB-DL.mkv",
        "size": 3647823184,
        "progress": 1.0,
    },
    {
        "name": "Pack/The.Rings.of.Power.S03E04.1080p.WEB-DL.mkv",
        "size": 3246219102,
        "progress": 1.0,
    },
    {"name": "Pack/movie.nfo", "size": 2048, "progress": 1.0},
]


def test_episodes_built_from_torrent_files(monkeypatch):
    """Серии берутся из файлов торрента, а не из очереди Sonarr."""
    fake = FakeQbittorrent(SEASON_PACK_FILES)
    monkeypatch.setattr(downloads, "qbittorrent", lambda: fake)

    item = {
        "id": "6b8d0fd5",
        "title": "The Rings of Power",
        "media_type": "tv",
        "tmdb_id": 84773,
        "size": 15869218547.0,
        "size_human": "14.8 ГБ",
        "progress": 1.0,
        "status": "completed",
        "episodes": [{"episode": number} for number in range(1, 9)],
        "season": 3,
    }

    result = downloads._apply_client([item])[0]

    assert [entry["episode"] for entry in result["episodes"]] == [1, 2, 3, 4]
    assert [entry["size_human"] for entry in result["episodes"]] == [
        "4.3 ГБ",
        "4.1 ГБ",
        "3.4 ГБ",
        "3.0 ГБ",
    ]
    # размер пака остался в заголовке, а не размножился по сериям
    assert result["size_human"] == "14.8 ГБ"
    assert fake.calls == ["6b8d0fd5"]


def test_no_episodes_when_torrent_unknown(monkeypatch):
    """Торрент уже удалён — не выдумываем серии из очереди Sonarr."""
    fake = FakeQbittorrent([])
    monkeypatch.setattr(downloads, "qbittorrent", lambda: fake)

    item = {
        "id": "6b8d0fd5",
        "title": "The Rings of Power",
        "media_type": "tv",
        "tmdb_id": 84773,
        "size": 15869218547.0,
        "progress": 1.0,
        "status": "completed",
        "episodes": [{"episode": number, "size_human": "14.8 ГБ"} for number in range(1, 9)],
        "season": 3,
    }

    result = downloads._apply_client([item])[0]

    assert result["episodes"] == []


def test_torrent_files_are_cached(monkeypatch):
    fake = FakeQbittorrent(SEASON_PACK_FILES)
    monkeypatch.setattr(downloads, "qbittorrent", lambda: fake)
    item = {
        "id": "6b8d0fd5",
        "title": "The Rings of Power",
        "media_type": "tv",
        "tmdb_id": 84773,
        "episodes": [{"episode": 1}],
        "season": 3,
    }

    downloads._apply_client([item])
    downloads._apply_client([item])

    assert fake.calls == ["6b8d0fd5"]


def test_torrent_files_failure_does_not_break_page(monkeypatch):
    class Broken(FakeQbittorrent):
        def files(self, torrent_hash: str) -> list[dict]:
            raise RuntimeError("qbt is down")

    monkeypatch.setattr(downloads, "qbittorrent", lambda: Broken([]))
    item = {
        "id": "6b8d0fd5",
        "title": "The Rings of Power",
        "media_type": "tv",
        "tmdb_id": 84773,
        "episodes": [{"episode": 1}],
        "season": 3,
    }

    result = downloads._apply_client([item])[0]

    assert result["episodes"] == []
