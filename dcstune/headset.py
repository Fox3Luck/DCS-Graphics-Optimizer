# DCS Graphics Optimizer - Fox3 Managed Solutions Inc.
# Created 2026-12-26. Is the headset asleep? Reads when a Pimax headset entered and left standby from Pimax's
# own log, so a test run that nobody could see is not measured (#62). Read-only.
"""A headset that nobody wears goes to sleep, and the headset software then holds DCS to a slow fixed rate.
On a Pimax Crystal Light (2026-11-20) every run that measured a false 13 FPS lay inside a standby period in
Pimax's log, and a run that was asleep for only part of the time measured 23 FPS, which looks like a real result.

Only Pimax's software is known to write this down. For every other headset the answer is "unknown", which never
stops or delays a test."""
from __future__ import annotations

import os
import re
import time
from pathlib import Path

from . import winproc

PIMAX_SERVICE = "pi_server.exe"
_LINE = re.compile(r"^\[(\d\d-\d\d-\d\d \d\d:\d\d:\d\d)")
_STANDBY = re.compile(r"\bstandby mode (enter|leave)\b")
MAX_LOG_BYTES = 30_000_000


def _when(line: str) -> float | None:
    m = _LINE.match(line)
    try:
        return time.mktime(time.strptime(m.group(1), "%y-%m-%d %H:%M:%S")) if m else None
    except (ValueError, OverflowError):
        return None


def standby_events(text: str, whole: bool = True) -> list[tuple[float, bool]]:
    """[(time, asleep)] in the order Pimax's log has them. The log starts anew with the headset software,
    and the headset is awake then. whole=False: only the end of the log was read, so its first line says
    nothing about the headset."""
    out: list[tuple[float, bool]] = []
    for line in text.splitlines():
        if whole and not out:
            t = _when(line)
            if t is not None:
                out.append((t, False))
        m = _STANDBY.search(line)
        if m:
            t = _when(line)
            if t is not None:
                out.append((t, m.group(1) == "enter"))
    return out


def asleep_seconds(events: list[tuple[float, bool]], t0: float, t1: float) -> float:
    """How long the headset was asleep between two moments."""
    total = 0.0
    for n, (t, asleep) in enumerate(events):
        if asleep:
            end = events[n + 1][0] if n + 1 < len(events) else t1
            total += max(0.0, min(end, t1) - max(t, t0))
    return total


def _service_running() -> bool:
    try:
        out = winproc.run(["tasklist", "/FI", f"IMAGENAME eq {PIMAX_SERVICE}", "/FO", "CSV", "/NH"],
                          capture_output=True, text=True, errors="replace",
                          creationflags=getattr(winproc.subprocess, "CREATE_NO_WINDOW", 0), timeout=20).stdout
    except Exception:
        return False
    return PIMAX_SERVICE in (out or "").lower()


def _newest_log() -> Path | None:
    base = os.environ.get("LOCALAPPDATA")
    if not base:
        return None
    logs = [(p.stat().st_mtime, p.name, p) for p in (Path(base) / "Pimax" / "runtime").glob("pvr_srv_log_*.txt")]
    return max(logs)[2] if logs else None


def read_events(runtime: str | None) -> list[tuple[float, bool]] | None:
    """The sleep and wake moments of the headset in use, or None when they can't be known: another headset,
    Pimax's software not running, or no log that can be read."""
    if runtime != "Pimax" or not _service_running():
        return None
    try:
        path = _newest_log()
        if path is None:
            return None
        with open(path, "rb") as f:
            skipped = max(0, path.stat().st_size - MAX_LOG_BYTES)
            f.seek(skipped)
            return standby_events(f.read().decode("utf-8", errors="replace"), whole=not skipped) or None
    except OSError:
        return None


def asleep(runtime: str | None) -> bool | None:
    """True or False, or None when it can't be known."""
    events = read_events(runtime)
    return events[-1][1] if events else None
