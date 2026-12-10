# DCS Graphics Optimizer - Fox3 Managed Solutions Inc.
# Created 2026-12-10. The optional autoexec.cfg line that draws the HUD and MFDs after upscaling (#68).
"""One optional line in the DCS profile's Config\\autoexec.cfg:

    HUD_MFD_after_DLSS = true

With DLSS, DLAA or FSR, DCS can soften the HUD and the cockpit displays along with the rest of
the picture; this line has DCS draw them after upscaling so they stay sharp. The tool only ever
adds or takes out its own two lines (a comment and the setting). Whatever else the player keeps
in the file is left exactly as it was, and the file is backed up before the first change.
"""
from __future__ import annotations

import re
import shutil
import time
from pathlib import Path

SETTING = "HUD_MFD_after_DLSS = true"
MARK = "-- Added by DCS Graphics Optimizer: draw the HUD and MFDs after upscaling (Undo in the app takes it out)"
_ON = re.compile(r"^\s*HUD_MFD_after_DLSS\s*=\s*true\b")


def path(profile_dir) -> Path:
    return Path(profile_dir) / "Config" / "autoexec.cfg"


def uses_upscaler(options: dict) -> bool:
    """Do these settings run DCS through an upscaler or DLAA, where the line makes a difference?"""
    return options.get("graphics.Upscaling") in ("DLSS", "FSR") or options.get("graphics.AA") == "DLAA"


def _read(p: Path) -> str | None:
    try:
        # surrogateescape: any byte that isn't UTF-8 is written back exactly as it was
        return p.read_bytes().decode("utf-8", errors="surrogateescape")
    except FileNotFoundError:
        return None


def _write(p: Path, text: str) -> None:
    from .optionslua import atomic_write
    atomic_write(p, text.encode("utf-8", errors="surrogateescape"))


def is_on(p: Path) -> bool:
    """Is the setting already switched on in the file (by the player or by us)?"""
    text = _read(p)
    return bool(text) and any(_ON.match(line) for line in text.splitlines())


def add(p: Path) -> dict | None:
    """Add the line. Returns what was done, for remove(), or None when it was already on.
    An existing file is backed up first and only added to; a missing one is created."""
    text = _read(p)
    if text is not None and any(_ON.match(line) for line in text.splitlines()):
        return None
    nl = "\r\n" if text and "\r\n" in text else "\n"
    if text is None:
        p.parent.mkdir(parents=True, exist_ok=True)
        try:      # create only: a file that appeared in the meantime is never overwritten (red-team)
            with open(p, "xb") as f:
                f.write((MARK + nl + SETTING + nl).encode("utf-8"))
        except FileExistsError:
            return add(p)
        return {"created": True, "backup": None, "at": time.strftime("%Y-%m-%d %H:%M")}
    backup = p.with_name(f"autoexec.cfg.dcsgo-{time.strftime('%Y%m%d-%H%M%S')}.bak")
    shutil.copy2(p, backup)
    # A last line without a line break gets one, so our lines start on their own; remove() takes
    # it out again, so Undo gives back the file byte for byte (found on the test PC, 2026-12-10).
    sep = nl if text and not text.endswith(("\n", "\r")) else ""
    _write(p, text + sep + MARK + nl + SETTING + nl)
    return {"created": False, "backup": backup.name, "sep": sep, "at": time.strftime("%Y-%m-%d %H:%M")}


def has_ours(p: Path) -> bool:
    """Are this tool's two lines in the file?"""
    lines = [line.strip() for line in (_read(p) or "").splitlines()]
    return any(a == MARK and b == SETTING for a, b in zip(lines, lines[1:]))


def remove(p: Path, state: dict | None) -> bool:
    """Take our two lines out again, leaving everything else in the file as it is. A file this tool
    created is deleted when nothing else was added to it since. True if the line was taken out."""
    text = _read(p)
    if text is None:
        return False
    lines = text.splitlines(keepends=True)
    keep, i, removed, at_end = [], 0, False, False
    while i < len(lines):
        if (lines[i].strip() == MARK and i + 1 < len(lines) and lines[i + 1].strip() == SETTING):
            i, removed = i + 2, True
            at_end = i == len(lines)
            continue
        keep.append(lines[i])
        i += 1
    if not removed:
        return False
    rest = "".join(keep)
    sep = (state or {}).get("sep")
    if at_end and sep in ("\n", "\r\n") and rest.endswith(sep):
        rest = rest[:-len(sep)]       # the line break add() put after the player's last line
    if (state or {}).get("created") and not rest.strip():
        p.unlink()
    else:
        _write(p, rest)
    return True
