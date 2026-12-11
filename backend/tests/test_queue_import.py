from __future__ import annotations

from app.services import queue_import


class FakeRadarr:
    enabled = True

    def __init__(self, queue: list[dict] | None = None) -> None:
        self.records = queue or []
        self.imported: list[list[dict]] = []

    def queue(self):
        return self.records

    def manual_import(self, files):
        self.imported.append(files)
        return {}


def _record(**overrides):
    record = {
        "movieId": 109,
        "status": "completed",
        "title": "DzhentlmenyBDRip2160p.mkv",
        "outputPath": "/downloads/DzhentlmenyBDRip2160p.mkv",
        "downloadId": "1C5DC58A97D1E75D6A76C3E7178EE380CD4FF0D2",
        "quality": {"quality": {"id": 19, "name": "Bluray-2160p"}},
        "statusMessages": [{"title": "x", "messages": ["Unable to parse file"]}],
    }
    record.update(overrides)
    return record


def setup_function(_func):
    queue_import._recent.clear()


def test_imports_completed_unparsed_by_movie_id():
    client = FakeRadarr([_record()])

    assert queue_import.import_unparsed(arr=client, now=100.0) == 1
    assert len(client.imported) == 1
    file = client.imported[0][0]
    assert file["movieId"] == 109
    assert file["path"] == "/downloads/DzhentlmenyBDRip2160p.mkv"
    assert file["quality"]["quality"]["id"] == 19
    assert file["downloadId"].startswith("1C5DC58A")


def test_skips_records_that_are_not_completed():
    client = FakeRadarr([_record(status="downloading")])
    assert queue_import.import_unparsed(arr=client, now=100.0) == 0
    assert client.imported == []


def test_skips_records_without_parse_error():
    client = FakeRadarr([_record(statusMessages=[])])
    assert queue_import.import_unparsed(arr=client, now=100.0) == 0


def test_skips_records_without_movie():
    client = FakeRadarr([_record(movieId=0)])
    assert queue_import.import_unparsed(arr=client, now=100.0) == 0


def test_does_not_repeat_command_while_radarr_copies():
    client = FakeRadarr([_record()])

    assert queue_import.import_unparsed(arr=client, now=100.0) == 1
    assert queue_import.import_unparsed(arr=client, now=200.0) == 0
    assert len(client.imported) == 1

    later = 100.0 + queue_import.RETRY_AFTER + 1
    assert queue_import.import_unparsed(arr=client, now=later) == 1


def test_skips_file_below_profile_and_searches():
    """480p под 4K-профилем не импортируем: просим Radarr искать другой релиз."""

    class Client(FakeRadarr):
        def __init__(self, queue=None) -> None:
            super().__init__(queue)
            self.searched: list[int] = []

        def quality_profile(self, _profile_id: int) -> dict:
            return {
                "items": [
                    {"quality": {"name": "Bluray-2160p"}, "allowed": True},
                    {"quality": {"name": "Bluray-480p"}, "allowed": False},
                ]
            }

        def search_movie(self, movie_id: int) -> None:
            self.searched.append(movie_id)

    record = _record(
        quality={"quality": {"name": "Bluray-480p"}},
        movie={"id": 109, "qualityProfileId": 8},
    )
    client = Client([record])

    assert queue_import.import_unparsed(arr=client) == 0
    assert client.imported == []
    assert client.searched == [109]


def test_replaces_guessed_720p_by_size():
    """У раздачи без тегов Radarr поставил 720p, но 8.9 ГБ под 720p не бывает."""

    class Client(FakeRadarr):
        def quality_profile(self, _profile_id: int) -> dict:
            return {
                "items": [
                    {"quality": {"name": "Bluray-2160p", "resolution": 2160}, "allowed": True},
                    {"quality": {"name": "WEBDL-1080p", "resolution": 1080}, "allowed": True},
                    {"quality": {"name": "Bluray-1080p", "resolution": 1080}, "allowed": True},
                ]
            }

        def search_movie(self, _movie_id: int) -> None:  # pragma: no cover
            raise AssertionError("не должен искать")

    record = _record(
        outputPath="/downloads/Ходячий замок [Howl's Moving Castle]/Ходячий замок.mkv",
        size=9_535_939_973,
        quality={"quality": {"id": 5, "name": "WEBDL-720p"}},
        movie={"id": 251, "qualityProfileId": 12, "runtime": 119},
    )
    client = Client([record])

    assert queue_import.import_unparsed(arr=client) == 1
    file = client.imported[0][0]
    assert file["quality"]["quality"]["name"] == "Bluray-1080p"
    assert file["size"] == 9_535_939_973


def test_imports_when_quality_is_allowed():
    class Client(FakeRadarr):
        def quality_profile(self, _profile_id: int) -> dict:
            return {"items": [{"quality": {"name": "Bluray-2160p"}, "allowed": True}]}

        def search_movie(self, _movie_id: int) -> None:  # pragma: no cover
            raise AssertionError("не должен искать")

    client = Client([_record(movie={"id": 109, "qualityProfileId": 8})])

    assert queue_import.import_unparsed(arr=client) == 1
    assert client.imported


def test_imports_bluray_folder_by_resolving_video_file():
    """BDMV: Radarr ждёт файл, а не папку — берём самый крупный поток."""

    class Client(FakeRadarr):
        def __init__(self, queue=None) -> None:
            super().__init__(queue)
            self.folders: list[str] = []

        def manual_import_candidates(self, folder: str, _movie_id: int):
            self.folders.append(folder)
            return [
                {"path": f"{folder}/BDMV/STREAM/00001.m2ts", "size": 100},
                {"path": f"{folder}/BDMV/STREAM/00000.m2ts", "size": 62_000_000_000,
                 "quality": {"quality": {"id": 31, "name": "Remux-2160p"}},
                 "languages": [{"id": 2, "name": "Russian"}]},
                {"path": f"{folder}/BDMV/STREAM/00002.m2ts", "size": 50},
                {"path": f"{folder}/BDMV/index.bdmv", "size": 10},
            ]

    record = _record(
        outputPath="/downloads/Ford_v_Ferrari.Remux.UHD.4K.Atmos.RusATMOS",
        quality={"quality": {"id": 31, "name": "Remux-2160p"}},
    )
    client = Client([record])

    assert queue_import.import_unparsed(arr=client, now=100.0) == 1
    file = client.imported[0][0]
    assert file["path"].endswith("/BDMV/STREAM/00000.m2ts")
    assert file["quality"]["quality"]["name"] == "Remux-2160p"
    assert file["languages"] == [{"id": 2, "name": "Russian"}]
    assert file["movieId"] == 109


def test_skips_folder_without_video_candidates():
    class Client(FakeRadarr):
        def manual_import_candidates(self, _folder: str, _movie_id: int):
            return [{"path": "/downloads/x/BDMV/index.bdmv", "size": 10}]

    client = Client([_record(outputPath="/downloads/x")])

    assert queue_import.import_unparsed(arr=client, now=100.0) == 0
    assert client.imported == []


def test_skips_file_with_other_year_in_name():
    """Подмена релиза: раздача «The Fall (2008)», а файл — Fall.2006."""

    class Client(FakeRadarr):
        def __init__(self, queue=None) -> None:
            super().__init__(queue)
            self.searched: list[int] = []

        def search_movie(self, movie_id: int) -> None:
            self.searched.append(movie_id)

    record = _record(
        outputPath="/downloads/The Fall (2008)/Fall.2006.BDRip.1080p.AV1.Opus.mkv",
        movie={"id": 109, "title": "The Fall", "originalTitle": "The Fall", "year": 2008},
    )
    client = Client([record])

    assert queue_import.import_unparsed(arr=client, now=100.0) == 0
    assert client.imported == []
    assert client.searched == [109]


def test_imports_file_with_matching_year():
    record = _record(
        outputPath="/downloads/The Fall (2008)/The.Fall.2008.BDRip.1080p.mkv",
        movie={"id": 109, "title": "The Fall", "originalTitle": "The Fall", "year": 2008},
    )
    client = FakeRadarr([record])

    assert queue_import.import_unparsed(arr=client, now=100.0) == 1
    assert client.imported[0][0]["path"].endswith("The.Fall.2008.BDRip.1080p.mkv")


def test_imports_file_with_year_inside_title():
    record = _record(
        outputPath="/downloads/Blade Runner 2049 (2017)/Blade.Runner.2049.2017.BDRip.mkv",
        movie={
            "id": 109,
            "title": "Бегущий по лезвию 2049",
            "originalTitle": "Blade Runner 2049",
            "year": 2017,
        },
    )
    client = FakeRadarr([record])

    assert queue_import.import_unparsed(arr=client, now=100.0) == 1
    assert client.imported != []
