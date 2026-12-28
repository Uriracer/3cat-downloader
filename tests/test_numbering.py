"""Series numbered from a fixed point (El detectiu Conan): alignment, joining parts, Sonarr."""
from __future__ import annotations

import copy
import shutil
import subprocess
from pathlib import Path
from typing import Optional

import pytest

from test_arr import KEY, TVMAZE, _no_network, add, arr, items, newznab, sab  # noqa: F401  (fixtures)
from tresdl.arr import releases as rl
from tresdl.arr.join import JoinError, join_parts, merge_vtt
from tresdl.arr.numbering import align, parse_tvdb_number, strip_part
from tresdl.models import Episode, JobStatus, Program

CONAN_ID = 120086583
TVDB_ID = 72454


def tvdb(season: int, number: int, absolute: Optional[int], title: str, minutes: int = 25) -> list:
    return [season, number, "2026-01-01", absolute, minutes, title]


def cat(absolute: int, title: str, minutes: float = 24.6, season: int = 30) -> Episode:
    """A 3cat episode: its own (wrong) season numbers, the absolute number that counts."""
    return Episode(id=6000 + absolute, program_id=CONAN_ID, program_title="Detectiu Conan", title=title,
                   raw_title=title, season_number=season, episode_number=absolute - 8, absolute_number=absolute,
                   air_date="2026-12-08", duration_seconds=int(minutes * 60))


TVDB_ROWS = [
    tvdb(0, 1, None, "A special"),                                   # specials never count
    tvdb(1, 1, 1, "The Unstated Alibi"),
    tvdb(1, 2, 2, "The Birthday Party (Part One)"),
    tvdb(1, 3, 3, "The Birthday Party (Part Two)"),
    tvdb(2, 1, 4, 'Episode "ZERO"', minutes=50),
    tvdb(2, 2, 5, "Follow Them! Detective Taxi 3"),
    tvdb(2, 3, 6, "The Lover on Pont Koitani (Tottori Tour)"),
    tvdb(2, 4, 7, "The Lover on Pont Koitani (Misasa Tour)"),
    tvdb(2, 5, 8, "Moji Mystery (Mojiko Part)"),                      # "parts" 3cat doesn't mark
    tvdb(2, 6, 9, "Moji Mystery (Kokura Part)"),
    tvdb(2, 7, 10, "Double Alibi"),
    tvdb(2, 8, 11, "Double Alibi 2"),
    tvdb(2, 9, None, "TBA"),                                         # no absolute number yet
]
CONAN = [
    cat(9, "Abans del punt de numeració"),
    cat(10, "El testimoni que no vol parlar"),
    cat(11, "La festa d'aniversari (1a part)"),
    cat(12, "La festa d'aniversari (2a part)"),
    cat(13, "Episodi zero: el cas de l'aquari. 1ª part", minutes=23.4),
    cat(14, "Episodi zero: el cas de l'aquari. 2ª part", minutes=25.0),
    cat(15, "Taxi! Segueixi aquell cotxe! 3"),
    cat(16, "L'amant desaparegut (1a part)"),
    cat(17, "L'amant desaparegut (2a part)"),
    cat(18, "La ruta del misteri. Part del port de Moji"),
    cat(19, "La ruta del misteri. Part de Kokura"),
    cat(20, "La doble coartada", minutes=49.5),
    cat(21, "Un capítol que TheTVDB encara no té"),
]


def numbered(n) -> list[tuple[list[int], list[str]]]:
    return [([v.absolute_number for v in m.videos], [t.label for t in m.tvdb]) for m in n.matches]


# --------------------------------------------------------------------------- alignment

def test_align_from_a_fixed_point() -> None:
    n = align(CONAN, TVDB_ROWS, 10, 1, 1)
    assert numbered(n) == [
        ([10], ["S01E01"]), ([11], ["S01E02"]), ([12], ["S01E03"]),
        ([13, 14], ["S02E01"]),                       # split by 3cat: both parts are one episode
        ([15], ["S02E02"]), ([16], ["S02E03"]), ([17], ["S02E04"]),   # parts confirmed by name
        ([18], ["S02E05"]), ([19], ["S02E06"]),
        ([20], ["S02E07", "S02E08"]),                 # one 3cat video, two TheTVDB episodes
        ([21], ["S02E09"]),
    ]
    assert n.stopped == ""
    assert n.matches[3].joined and not n.matches[0].joined
    assert numbered(type(n)(n.season(1))) == [([10], ["S01E01"]), ([11], ["S01E02"]), ([12], ["S01E03"])]
    assert n.episode(2, 8).videos[0].absolute_number == 20 and n.episode(3, 1) is None
    assert n.absolute(4).videos[1].absolute_number == 14 and n.absolute(99) is None
    assert n.of_video(6014) is n.matches[3]


def test_align_stops_rather_than_guessing() -> None:
    # A wrong fixed point: caught at the first two-part story, and nothing is offered.
    wrong = align(CONAN, TVDB_ROWS, 10, 1, 2)
    assert wrong.matches == [] and "capítol 10 de 3cat" in wrong.stopped and "S01E02" in wrong.stopped
    # A drift after a confirmed part: what came after it is dropped, what came before stays.
    skipped = [e for e in CONAN if e.absolute_number != 15] + [cat(15, "Un altre capítol (1a part)")]
    drift = align(skipped, TVDB_ROWS, 10, 1, 1)
    assert numbered(drift)[-1] == ([13, 14], ["S02E01"]) and "capítol 15" in drift.stopped
    # The 2nd part isn't on 3cat yet: wait for it.
    waiting = align(CONAN[:5], TVDB_ROWS, 10, 1, 1)
    assert numbered(waiting)[-1] == ([12], ["S01E03"]) and "2a part" in waiting.stopped
    # TheTVDB doesn't know the next episode yet.
    short = align(CONAN, TVDB_ROWS[:-1], 10, 1, 1)
    assert numbered(short)[-1] == ([20], ["S02E07", "S02E08"]) and "encara no té" in short.stopped
    # A fixed point TheTVDB doesn't have.
    assert "S09E09" in align(CONAN, TVDB_ROWS, 10, 9, 9).stopped


def test_align_over_missing_numbers() -> None:
    """Episodes no longer on 3cat keep their place; a missing long one counts as two parts."""
    gaps = [e for e in CONAN if e.absolute_number not in (11, 13, 14)]
    n = align(gaps, TVDB_ROWS, 10, 1, 1)
    assert numbered(n)[:3] == [([10], ["S01E01"]), ([12], ["S01E03"]), ([15], ["S02E02"])]
    half = [e for e in CONAN if e.absolute_number != 13]        # one part gone: can't be joined, skipped
    assert numbered(align(half, TVDB_ROWS, 10, 1, 1))[3] == ([15], ["S02E02"])


def test_helpers() -> None:
    assert parse_tvdb_number("S30E09") == (30, 9) and parse_tvdb_number(" 30x9 ") == (30, 9)
    assert parse_tvdb_number("s1 e2") == (1, 2) and parse_tvdb_number("1098") is None
    assert strip_part("Episodi zero: el cas de l'aquari. 1ª part") == "Episodi zero: el cas de l'aquari"
    assert strip_part("La festa (2a part)") == "La festa" and strip_part("1a part") == "1a part"
    assert rl.episode_name("Detective Conan", season=2, episode=7, last_episode=8, title="La doble coartada",
                           height=1080).startswith("Detective.Conan.S02E07E08.La.doble.coartada.CATALAN")
    token = rl.Token(kind="e", title="x", videos=[1, 2], join=True)
    assert rl.Token.decode(token.encode()).join is True
    assert rl.Token.decode(rl.Token(kind="e", title="x", videos=[1]).encode()).join is False


# --------------------------------------------------------------------------- joining

def test_merge_vtt() -> None:
    one = ("WEBVTT\n\nRegion: id=r1 width=100% lines=3\nRegion: id=r2 width=100% lines=2\n\n\n"
           "1\n00:00:01.000 --> 00:00:02.500 region:r1 line:88%\nHola\n")
    two = ("\ufeffWEBVTT\r\n\r\nRegion: id=r1 width=95% lines=1\r\n\r\n"
           "00:01.000 --> 00:02.000 region:r1\r\nAdéu\r\n\r\n2\r\n00:03.000 --> 00:04.000\r\nFi\r\n")
    merged = merge_vtt([one, None, two], [0.0, 60.0, 1403.25])
    assert merged == (
        "WEBVTT\n\nRegion: id=r1 width=100% lines=3\nRegion: id=r2 width=100% lines=2\n\n"
        "Region: id=p3r1 width=95% lines=1\n\n"
        "1\n00:00:01.000 --> 00:00:02.500 region:r1 line:88%\nHola\n\n"
        "00:23:24.250 --> 00:23:25.250 region:p3r1\nAdéu\n\n2\n00:23:26.250 --> 00:23:27.250\nFi\n")
    assert merge_vtt([None, "WEBVTT\n\n00:00.000 --> 00:01.000\nx\n"], [0, 10]) == \
        "WEBVTT\n\n00:00:10.000 --> 00:00:11.000\nx\n"


def _ffmpeg() -> Optional[str]:
    try:
        from tresdl.runtime import ffmpeg_exe
        return ffmpeg_exe()
    except Exception:
        return shutil.which("ffmpeg")


def _clip(ffmpeg: str, path: Path, seconds: int, tone: int) -> None:
    subprocess.run([ffmpeg, "-y", "-loglevel", "error", "-f", "lavfi", "-i", f"testsrc=size=64x48:rate=10:duration={seconds}",
                    "-f", "lavfi", "-i", f"sine=frequency={tone}:duration={seconds}", "-c:v", "mpeg4", "-c:a", "aac",
                    "-shortest", str(path)], check=True, capture_output=True)


def test_join_parts_with_ffmpeg(tmp_path: Path) -> None:
    ffmpeg = _ffmpeg()
    if not ffmpeg:
        pytest.skip("ffmpeg not available")
    p1, p2 = tmp_path / "Conan.S02E01.part1.mp4", tmp_path / "Conan.S02E01.part2.mp4"
    _clip(ffmpeg, p1, 2, 440)
    _clip(ffmpeg, p2, 3, 660)
    (tmp_path / "Conan.S02E01.part1.ca.vtt").write_text("WEBVTT\n\n00:00:00.500 --> 00:00:01.000\nU\n", encoding="utf-8")
    (tmp_path / "Conan.S02E01.part2.ca.vtt").write_text("WEBVTT\n\n00:00:00.500 --> 00:00:01.000\nDos\n", encoding="utf-8")
    out = tmp_path / "Conan.S02E01.mp4"
    join_parts([p1, p2], out, lambda: ffmpeg)
    from tresdl.arr.join import duration
    assert abs(duration(ffmpeg, out) - 5.0) < 0.3
    vtt = (tmp_path / "Conan.S02E01.ca.vtt").read_text(encoding="utf-8")
    assert "00:00:00.500 --> 00:00:01.000\nU" in vtt and "\nDos" in vtt and "00:00:02." in vtt
    assert sorted(p.name for p in tmp_path.iterdir()) == ["Conan.S02E01.ca.vtt", "Conan.S02E01.mp4"]
    with pytest.raises(JoinError):
        join_parts([p1, p2], out, lambda: ffmpeg)            # parts gone


# --------------------------------------------------------------------------- Sonarr

@pytest.fixture()
def conan(arr, monkeypatch):  # noqa: F811
    client = arr["client"]
    client.programs.append(Program(id=CONAN_ID, slug="detectiu-conan", title="Detectiu Conan"))
    client.episodes[CONAN_ID] = CONAN
    plain = client.get_episode

    def get_episode(video_id: int) -> Episode:
        found = [e for e in CONAN if e.id == video_id]
        return copy.deepcopy(found[0]) if found else plain(video_id)

    monkeypatch.setattr(client, "get_episode", get_episode)
    skyhook = {"title": "Detective Conan", "episodes": [
        {"seasonNumber": r[0], "episodeNumber": r[1], "airDate": r[2], "absoluteEpisodeNumber": r[3],
         "runtime": r[4], "title": r[5]} for r in TVDB_ROWS]}
    monkeypatch.setitem(TVMAZE, f"https://skyhook.sonarr.tv/v1/tvdb/shows/en/{TVDB_ID}", skyhook)
    monkeypatch.setitem(TVMAZE, "https://skyhook.sonarr.tv/v1/tvdb/search/en/?term=Detective Conan",
                        [{"tvdbId": TVDB_ID, "title": "Detective Conan", "firstAired": "1996-01-08"}])
    return arr


def _map(http, **extra):
    return http.post("/api/arr/mappings", json={"kind": "series", "title": "Detectiu Conan",
                                                "remote_id": TVDB_ID, **extra})


def _names(found: list[dict]) -> list[str]:
    return [f["title"].split(".CATALAN")[0] for f in found]


def test_sonarr_gets_thetvdb_numbers(conan) -> None:
    http = conan["http"]
    r = _map(http, anchor_3cat="10", anchor_tvdb="S01E01")
    assert r.status_code == 200, r.text
    assert r.json()["anchor"] == [10, 1, 1]
    # 3cat calls capítol 15 "S30E07"; Sonarr asks for TheTVDB's S02E02 and gets it.
    found = items(newznab(http, t="tvsearch", tvdbid=str(TVDB_ID), season="2", ep="2"))
    assert [(f["title"].split(".CATALAN")[0], f["season"], f["episode"], f["tvdbid"]) for f in found] == [
        ("Detective.Conan.S02E02.Taxi.Segueixi.aquell.cotxe.3", "2", "2", str(TVDB_ID))]
    assert rl.Token.decode(found[0]["link"].split("/arr/nzb/")[1].split(".nzb")[0]).videos == [6015]
    assert items(newznab(http, t="tvsearch", tvdbid=str(TVDB_ID), season="30", ep="7")) == []
    # The split episode: both parts in one release, joined after downloading.
    split = items(newznab(http, t="tvsearch", tvdbid=str(TVDB_ID), season="2", ep="1"))
    assert _names(split) == ["Detective.Conan.S02E01.Episodi.zero.el.cas.de.laquari"]
    token = rl.Token.decode(split[0]["link"].split("/arr/nzb/")[1].split(".nzb")[0])
    assert token.videos == [6013, 6014] and token.join
    assert split[0]["size"] > rl.estimate_size(25 * 60, 1080) * 1.5
    # The double one, and a season search: a pack (without the split episode) and every episode.
    assert _names(items(newznab(http, t="tvsearch", tvdbid=str(TVDB_ID), season="2", ep="8"))) == [
        "Detective.Conan.S02E07E08.La.doble.coartada"]
    season = _names(items(newznab(http, t="tvsearch", tvdbid=str(TVDB_ID), season="1")))
    assert season == ["Detective.Conan.S01", "Detective.Conan.S01E01.El.testimoni.que.no.vol.parlar",
                      "Detective.Conan.S01E02.La.festa.daniversari.1a.part",
                      "Detective.Conan.S01E03.La.festa.daniversari.2a.part"]
    pack = items(newznab(http, t="tvsearch", tvdbid=str(TVDB_ID), season="2"))[0]
    pack_token = rl.Token.decode(pack["link"].split("/arr/nzb/")[1].split(".nzb")[0])
    assert 6013 not in pack_token.videos and pack_token.names["6020"].startswith("Detective.Conan.S02E07E08")
    # Before the fixed point nothing is offered, whatever the search.
    every = items(newznab(http, t="tvsearch", tvdbid=str(TVDB_ID)))
    assert len(every) == 11 and not any("Abans" in f["title"] for f in every)
    # Sonarr's anime search, by TheTVDB's absolute number.
    assert _names(items(newznab(http, t="search", q="Detective Conan 05"))) == [
        "Detective.Conan.S02E02.Taxi.Segueixi.aquell.cotxe.3"]
    assert items(newznab(http, t="search", q="Detective Conan 99")) == []
    assert _names(items(newznab(http, t="search", q="Merlí 1"))) == []      # an ordinary query stays ordinary


def test_rss_of_a_numbered_series(conan) -> None:
    http, client = conan["http"], conan["client"]
    client.recent = [CONAN[-1], CONAN[5], CONAN[4], CONAN[0]]       # newest first, both parts, a pre-anchor one
    _map(http, anchor_3cat="10", anchor_tvdb="S01E01")
    feed = items(newznab(http, t="tvsearch", cat="5030,5040"))
    assert [(n, f["tvdbid"]) for n, f in zip(_names(feed), feed)] == [
        ("Detective.Conan.S02E09.Un.capitol.que.TheTVDB.encara.no.te", str(TVDB_ID)),
        ("Detective.Conan.S02E01.Episodi.zero.el.cas.de.laquari", str(TVDB_ID))]


def test_numbering_mapping_errors_and_report(conan) -> None:
    http = conan["http"]
    assert _map(http, anchor_3cat="10", anchor_tvdb="1").status_code == 422
    assert _map(http, anchor_3cat="", anchor_tvdb="S01E01").status_code == 422
    missing = _map(http, anchor_3cat="10", anchor_tvdb="S09E09")
    assert missing.status_code == 422 and "S09E09" in missing.json()["detail"]
    movie = http.post("/api/arr/mappings", json={"kind": "movie", "title": "Monster house", "remote_id": 999,
                                                 "anchor_3cat": "1", "anchor_tvdb": "S01E01"})
    assert movie.status_code == 422
    plain = _map(http)
    assert plain.status_code == 200 and "anchor" not in plain.json()
    assert "punt" in http.get("/api/arr/mappings/numbering", params={"title": "Detectiu Conan"}).json()["stopped"]

    _map(http, anchor_3cat="10", anchor_tvdb="1x1")
    report = http.get("/api/arr/mappings/numbering", params={"title": "Detectiu Conan"}).json()
    assert report["total"] == 11 and report["stopped"] == ""
    assert [v["number"] for v in report["matches"][3]["videos"]] == [13, 14]
    assert report["matches"][-2]["tvdb"][1] == {"label": "S02E08", "absolute": 11, "title": "Double Alibi 2"}
    saved = http.get("/api/arr/mappings").json()["mappings"]
    assert saved == [{"kind": "series", "title": "Detectiu Conan", "remote_id": TVDB_ID,
                      "remote_title": "Detective Conan", "anchor": [10, 1, 1]}]


def test_sab_joins_the_parts(conan, monkeypatch) -> None:
    http, manager, dl = conan["http"], conan["manager"], conan["tmp"] / "dl"
    _map(http, anchor_3cat="10", anchor_tvdb="S01E01")
    link = items(newznab(http, t="tvsearch", tvdbid=str(TVDB_ID), season="2", ep="1"))[0]["link"]
    nzo = sab(http, "addurl", name=link, cat="tv")["nzo_ids"][0]
    _eps, _cat, targets = manager.calls[-1]
    title = "Detective.Conan.S02E01.Episodi.zero.el.cas.de.laquari.CATALAN.1080p.WEB-DL.AAC.H264-3CAT"
    folder = dl / "tv" / title
    assert targets == {6013: str(folder / f"{title}.part1.mp4"), 6014: str(folder / f"{title}.part2.mp4")}

    calls = []

    def fake_join(parts, output, _ffmpeg):
        calls.append(([p.name for p in parts], output.name))
        if len(calls) == 1:
            raise JoinError("No s'han pogut unir les parts del capítol: prova")
        output.write_bytes(b"joined")
        for p in parts:
            p.unlink()

    monkeypatch.setattr("tresdl.arr.sabnzbd.join_parts", fake_join)
    folder.mkdir(parents=True)
    for job in manager.jobs():
        Path(job.target).write_bytes(b"x")
        job.status, job.output_path = JobStatus.COMPLETED, job.target
    failed = sab(http, "history")["history"]["slots"][0]
    assert failed["status"] == "Failed" and "prova" in failed["fail_message"]
    assert sab(http, "history")["history"]["slots"][0]["status"] == "Failed" and len(calls) == 1   # not retried alone
    assert sab(http, "retry", value=nzo)["status"] is True
    done = sab(http, "history")["history"]["slots"][0]
    assert done["status"] == "Completed" and done["storage"] == str(folder)
    assert calls[-1] == ([f"{title}.part1.mp4", f"{title}.part2.mp4"], f"{title}.mp4")
    assert sorted(p.name for p in folder.iterdir()) == [f"{title}.mp4"]
    sab(http, "history")
    assert len(calls) == 2                                                   # joined once
