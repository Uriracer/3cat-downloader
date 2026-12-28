"""Join the parts of one episode (3cat splits some one-hour specials in two).

The parts are concatenated with ffmpeg without re-encoding (same source, same
formats). Their sidecars follow: WebVTT subtitles are merged with the cues of
each part shifted by the length of the parts before it, and audio-described
copies are concatenated too (only when every part has one).
"""
from __future__ import annotations

import logging
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Callable, Optional

log = logging.getLogger(__name__)

_DURATION = re.compile(r"Duration:\s*(\d+):(\d{2}):(\d{2}(?:\.\d+)?)")
_TIMESTAMP = re.compile(r"(?:(\d+):)?(\d{2}):(\d{2})\.(\d{3})")
_REGION_ID = re.compile(r"(\bid[=:])(\S+)")          # "Region: id=r1 …" / "id:r1" in a REGION block
_CUE_REGION = re.compile(r"(\bregion:)(\S+)")         # cue setting "region:r1"


class JoinError(Exception):
    """The parts could not be joined (Catalan message)."""


def _run(cmd: list[str]) -> subprocess.CompletedProcess:
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
    return subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, creationflags=flags,
                          timeout=3600)


def duration(ffmpeg: str, path: Path) -> float:
    """Length of a video in seconds (ffmpeg's header line)."""
    proc = _run([ffmpeg, "-hide_banner", "-nostdin", "-i", str(path)])
    match = _DURATION.search(proc.stderr.decode("utf-8", "replace"))
    if not match:
        raise JoinError(f"No s'ha pogut llegir la durada de {path.name}.")
    hours, minutes, seconds = match.groups()
    return int(hours) * 3600 + int(minutes) * 60 + float(seconds)


def concat(ffmpeg: str, parts: list[Path], output: Path) -> None:
    """``output`` = ``parts`` one after the other, streams copied."""
    listing = output.with_name(output.name + ".parts.txt")
    tmp = output.with_name(f".{output.stem}.joining{output.suffix}")
    lines = ["file '" + str(p.resolve()).replace("'", "'\\''") + "'" for p in parts]
    listing.write_text("\n".join(lines) + "\n", encoding="utf-8")
    try:
        proc = _run([ffmpeg, "-y", "-nostdin", "-nostats", "-loglevel", "error", "-f", "concat", "-safe", "0",
                     "-i", str(listing), "-map", "0", "-c", "copy", "-movflags", "+faststart", str(tmp)])
        if proc.returncode != 0 or not tmp.exists() or tmp.stat().st_size == 0:
            raise JoinError("No s'han pogut unir les parts del capítol: "
                            + proc.stderr.decode("utf-8", "replace")[-300:].strip())
        os.replace(tmp, output)
    finally:
        for leftover in (listing, tmp):
            try:
                leftover.unlink()
            except OSError:
                pass


def _shift(match: re.Match, seconds: float) -> str:
    hours, minutes, secs, millis = match.groups()
    total = round((int(hours or 0) * 3600 + int(minutes) * 60 + int(secs)) * 1000 + int(millis) + seconds * 1000)
    total = max(total, 0)
    return f"{total // 3600000:02d}:{total // 60000 % 60:02d}:{total // 1000 % 60:02d}.{total % 1000:03d}"


def merge_vtt(texts: list[Optional[str]], offsets: list[float]) -> str:
    """One WebVTT from several, the cues of each shifted by its offset (seconds).

    ``None`` stands for a part without subtitles. Everything before the first
    cue of each file (regions, styles) goes to the top, and the regions of the
    later parts are renamed (3cat's files all call theirs ``r1``, ``r2``…) and
    so are the cues that use them.
    """
    head: list[str] = []
    cues: list[str] = []
    for index, (text, offset) in enumerate(zip(texts, offsets)):
        if text is None:
            continue
        prefix = f"p{index + 1}" if head else ""
        blocks = [b.strip("\n") for b in re.split(r"\n[ \t]*\n", text.replace("\r\n", "\n").lstrip("\ufeff"))]
        first_cue = next((i for i, b in enumerate(blocks) if "-->" in b), len(blocks))
        for number, block in enumerate(blocks[:first_cue]):
            lines = block.split("\n")
            if number == 0 and lines[0].startswith("WEBVTT"):
                if not head:
                    head.append(lines[0])
                lines = lines[1:]
            if prefix:
                lines = [_REGION_ID.sub(lambda m: m.group(1) + prefix + m.group(2), line) for line in lines]
            if any(line.strip() for line in lines):
                head.append("\n".join(lines))
        for block in blocks[first_cue:]:
            lines = []
            for line in block.split("\n"):
                if "-->" in line:
                    line = _TIMESTAMP.sub(lambda m: _shift(m, offset), line)
                    if prefix:
                        line = _CUE_REGION.sub(lambda m: m.group(1) + prefix + m.group(2), line)
                lines.append(line)
            if any(line.strip() for line in lines):
                cues.append("\n".join(lines))
    if not head:
        head.append("WEBVTT")
    return "\n\n".join(head + cues) + "\n"


def _sidecars(part: Path) -> dict[str, Path]:
    """Files next to ``part`` named after it: suffix after its stem -> path
    (``.ca.vtt``, `` (Audiodescripció).mp4``)."""
    out = {}
    for path in part.parent.iterdir():
        if path != part and path.name.startswith(part.stem) and path.is_file():
            out[path.name[len(part.stem):]] = path
    return out


def join_parts(parts: list[Path], output: Path, ffmpeg_getter: Callable[[], str]) -> None:
    """Join ``parts`` (and their sidecars) into ``output``; the parts are removed after."""
    missing = [p.name for p in parts if not p.is_file()]
    if missing:
        raise JoinError(f"Falten parts del capítol: {', '.join(missing)}.")
    ffmpeg = ffmpeg_getter()
    lengths = [duration(ffmpeg, p) for p in parts]
    offsets = [sum(lengths[:i]) for i in range(len(parts))]
    sidecars = [_sidecars(p) for p in parts]
    concat(ffmpeg, parts, output)
    for suffix in sorted({s for found in sidecars for s in found}):
        files = [found.get(suffix) for found in sidecars]
        target = output.with_name(output.stem + suffix)
        try:
            if suffix.lower().endswith(".vtt"):
                texts = [f.read_text(encoding="utf-8", errors="replace") if f else None for f in files]
                target.write_text(merge_vtt(texts, offsets), encoding="utf-8")
            elif suffix.lower().endswith(".mp4") and all(files):
                concat(ffmpeg, [f for f in files if f], target)
        except (OSError, JoinError) as exc:   # a sidecar never fails the episode
            log.warning("No s'ha pogut unir %s: %s", target.name, exc)
    for part, found in zip(parts, sidecars):
        for path in [part, *found.values()]:
            try:
                path.unlink()
            except OSError as exc:
                log.warning("No s'ha pogut esborrar %s: %s", path, exc)
