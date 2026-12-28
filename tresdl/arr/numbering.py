"""TheTVDB numbering of a 3cat programme, walked from one fixed point.

Some long series drift away from TheTVDB's numbering: 3cat numbers El detectiu
Conan as one long list ("capítol 1245") and splits a one-hour special in two
parts, so the difference with TheTVDB changes over time. With one fixed point
given by the user (3cat capítol 1098 = TheTVDB S30E09), the 3cat episodes after
it are matched to TheTVDB's regular episodes in order, one to one, except:

* a TheTVDB episode clearly longer than the 3cat one, completed by the next
  3cat episode: both 3cat parts are that episode (joined after downloading);
* a 3cat episode as long as two TheTVDB episodes: it is both (a multi-episode
  file, ``S35E07E08``);
* a 3cat number missing from the list (not, or no longer, on 3cat) still uses
  its TheTVDB episode (two numbers for a long one, which 3cat splits).

Two-part stories are the safety check: a 3cat "(1a part)" must fall on a
TheTVDB "(Part One)" (or on the first of two episodes named alike, "… (Tottori
Tour)" and "… (Misasa Tour)"), and a TheTVDB "(Part One)" on a 3cat "(1a part)".
At the first disagreement the walk stops, and the episodes matched since the
last agreement are dropped too (the drift started somewhere after it): Sonarr
gets no episode at all rather than a wrong one.

TheTVDB's absolute numbers are not used to walk (new episodes often lack
them): its regular episodes are ordered by season and number.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Optional

from ..models import Episode

#: A TheTVDB episode this much longer than the 3cat one was split by 3cat.
SPLIT_RATIO = 0.7
#: ...and the two 3cat parts together must last at least this share of it.
SPLIT_COVER = 0.8
#: A 3cat episode this much longer than the TheTVDB one holds two of them.
MULTI_RATIO = 1.6
#: A missing 3cat number on a TheTVDB episode at least this long (minutes)
#: counts as the two parts 3cat makes of it.
LONG_EPISODE_MINUTES = 40

_PART_3CAT = re.compile(r"\b(\d)\s*[aª]\s*part\b", re.I)
_PART_TVDB = re.compile(r"\(\s*part\s+(one|two|three|four|\d)\s*\)", re.I)
_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4}
_TRAILING = re.compile(r"^(.*\S)\s*\([^()]*\)\s*$")
_SE = re.compile(r"^\s*s?(\d{1,3})\s*[ex]\s*(\d{1,4})\s*$", re.I)


@dataclass
class TvdbEpisode:
    season: int
    number: int
    absolute: Optional[int] = None
    minutes: Optional[int] = None
    title: str = ""

    @property
    def label(self) -> str:
        return f"S{self.season:02d}E{self.number:02d}"


@dataclass
class Match:
    """3cat video(s) that are TheTVDB episode(s)."""
    videos: list[Episode]          # one, or the two parts of a split episode (joined)
    tvdb: list[TvdbEpisode]        # one, or two consecutive ones (multi-episode file)

    @property
    def joined(self) -> bool:
        return len(self.videos) > 1

    def has(self, season: int, number: int) -> bool:
        return any(t.season == season and t.number == number for t in self.tvdb)


@dataclass
class Numbering:
    matches: list[Match] = field(default_factory=list)
    stopped: str = ""      # why the walk ended before 3cat's last episode ("" = it didn't)

    def season(self, season: int) -> list[Match]:
        return [m for m in self.matches if m.tvdb[0].season == season]

    def episode(self, season: int, number: int) -> Optional[Match]:
        return next((m for m in self.matches if m.has(season, number)), None)

    def absolute(self, number: int) -> Optional[Match]:
        return next((m for m in self.matches if any(t.absolute == number for t in m.tvdb)), None)

    def of_video(self, video_id: int) -> Optional[Match]:
        return next((m for m in self.matches if any(v.id == video_id for v in m.videos)), None)


def parse_tvdb_number(text: str) -> Optional[tuple[int, int]]:
    """"S30E09", "30x9", "s30 e09" -> (30, 9)."""
    match = _SE.match(text or "")
    return (int(match.group(1)), int(match.group(2))) if match else None


def tvdb_episodes(rows: list[list[Any]]) -> list[TvdbEpisode]:
    """TheTVDB's regular episodes (no specials) in order, from ``SeriesNames.episodes``."""
    out = []
    for row in rows:
        if len(row) < 2 or not isinstance(row[0], int) or not isinstance(row[1], int) or row[0] <= 0:
            continue
        extra = list(row[3:6]) + [None] * (3 - len(row[3:6]))
        out.append(TvdbEpisode(row[0], row[1], extra[0] or None, extra[1] or None, str(extra[2] or "")))
    out.sort(key=lambda t: (t.season, t.number))
    return out


def strip_part(title: str) -> str:
    """"El cas de l'aquari. 1ª part" -> "El cas de l'aquari"."""
    cleaned = re.sub(r"[\s.,:;(\-]*\b\d\s*[aª]\s*part\b\)?", "", title or "", flags=re.I).strip()
    return cleaned or title


def _part_3cat(title: str) -> Optional[int]:
    match = _PART_3CAT.search(title or "")
    return int(match.group(1)) if match else None


def _stem(title: str) -> str:
    match = _TRAILING.match(title or "")
    return match.group(1).lower() if match else ""


def _part_tvdb(episodes: list[TvdbEpisode], i: int) -> Optional[int]:
    """Part number TheTVDB writes in episode ``i``'s title: "(Part Two)"."""
    match = _PART_TVDB.search(episodes[i].title)
    if not match:
        return None
    word = match.group(1).lower()
    return _WORDS.get(word) or int(word)


def _part_by_name(episodes: list[TvdbEpisode], i: int) -> Optional[int]:
    """Part number of episode ``i`` by name with its neighbours ("… (Tottori Tour)"
    followed by "… (Misasa Tour)"); only confirms a 3cat "(1a part)"."""
    stem = _stem(episodes[i].title)
    if not stem:
        return None
    part = 1
    while i - part >= 0 and _stem(episodes[i - part].title) == stem:
        part += 1
    if part > 1:
        return part
    if i + 1 < len(episodes) and _stem(episodes[i + 1].title) == stem:
        return 1
    return None


def _minutes(ep: Optional[Episode]) -> Optional[float]:
    return ep.duration_seconds / 60 if ep and ep.duration_seconds else None


def align(episodes: list[Episode], tvdb_rows: list[list[Any]], anchor_3cat: int,
          anchor_season: int, anchor_episode: int) -> Numbering:
    """Match ``episodes`` (one 3cat programme) to TheTVDB from the fixed point on."""
    tv = tvdb_episodes(tvdb_rows)
    start = next((i for i, t in enumerate(tv) if (t.season, t.number) == (anchor_season, anchor_episode)), None)
    if start is None:
        return Numbering(stopped=f"TheTVDB no té cap capítol S{anchor_season:02d}E{anchor_episode:02d}.")
    by_number: dict[int, Episode] = {}
    for ep in episodes:
        if ep.absolute_number and ep.absolute_number not in by_number:
            by_number[ep.absolute_number] = ep
    last = max(by_number, default=0)
    result = Numbering()
    confirmed = 0          # matches up to the last two-part story (or split) both sides agree on
    a, t = anchor_3cat, start
    while a <= last:
        if t >= len(tv):
            result.stopped = (f"TheTVDB encara no té el capítol que va després del {tv[-1].label}: "
                              f"el capítol {a} de 3cat i els següents s'oferiran quan hi sigui.")
            break
        cur = tv[t]
        ep = by_number.get(a)
        if ep is None:
            a += 2 if (cur.minutes or 0) >= LONG_EPISODE_MINUTES else 1
            t += 1
            continue
        mins = _minutes(ep)
        if cur.minutes and mins and mins < SPLIT_RATIO * cur.minutes:
            part2 = by_number.get(a + 1)
            if part2 is None and a + 1 > last:
                result.stopped = (f"El capítol {a} de 3cat és la 1a part del {cur.label} de TheTVDB: "
                                  "s'oferirà quan 3cat publiqui la 2a part.")
                break
            if part2 is None:              # the other part is no longer on 3cat: can't be joined
                a, t = a + 2, t + 1
                continue
            if mins + (_minutes(part2) or 0) < SPLIT_COVER * cur.minutes:
                result.stopped = (f"El capítol {a} de 3cat dura {mins:.0f} min i el {cur.label} de TheTVDB "
                                  f"{cur.minutes} min: cal revisar la numeració.")
                del result.matches[confirmed:]
                break
            result.matches.append(Match([ep, part2], [cur]))
            confirmed = len(result.matches)
            a, t = a + 2, t + 1
            continue
        if (cur.minutes and mins and mins > MULTI_RATIO * cur.minutes and t + 1 < len(tv)
                and tv[t + 1].season == cur.season):
            result.matches.append(Match([ep], [cur, tv[t + 1]]))
            a, t = a + 1, t + 2
            continue
        ours, theirs = _part_3cat(ep.title), _part_tvdb(tv, t)
        if (ours or theirs) and ours != (theirs or _part_by_name(tv, t)):
            result.stopped = (f"El capítol {a} de 3cat («{ep.title}») no sembla el {cur.label} de TheTVDB "
                              f"(«{cur.title}»): cal revisar la numeració.")
            del result.matches[confirmed:]
            break
        result.matches.append(Match([ep], [cur]))
        if ours:
            confirmed = len(result.matches)
        a, t = a + 1, t + 1
    return result
