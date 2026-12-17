# DCS Graphics Optimizer - Fox3 Managed Solutions Inc.
# Created 2026-12-14. Read-only stutter checks for the report (#64).
"""Common causes of stutter in DCS that have nothing to do with the graphics settings.

Every check here only READS: a few text files in the DCS profile folder, one Windows registry
value, and what the tool already knows about the PC. Nothing is changed, ever; the report
tells the player what was found and how to change it by hand if they want to.
Each finding is {"key", "title", "text", "fix"}.
"""
from __future__ import annotations

import re
from pathlib import Path

MAX_BYTES = 2 * 1024 * 1024          # never read more than this of any one file
OWN_HOOK = "dcstune_bench.lua"       # the tool's own test hook, only present during a test


def _text(p: Path) -> str | None:
    try:
        with open(p, "rb") as f:
            return f.read(MAX_BYTES).decode("utf-8", errors="replace")
    except OSError:
        return None


def _code(text: str) -> list[str]:
    """Lines with Lua comments and blank lines taken out."""
    out, i = [], 0
    while True:                       # one pass: block comments out, without a backtracking pattern
        a = text.find("--[[", i)
        if a < 0:
            out.append(text[i:]); break
        out.append(text[i:a])
        b = text.find("]]", a + 4)
        if b < 0:
            break                     # an unclosed block comment hides the rest of the file
        i = b + 2
    text = "".join(out)
    return [s for s in (re.sub(r"--.*$", "", line).strip() for line in text.splitlines()) if s]


def hotplug(profile: Path) -> dict | None:
    text = _text(profile / "Config" / "autoexec.cfg") or ""
    if any(re.match(r"no_device_hotplug\s*=\s*true\b", line) for line in _code(text)):
        return None
    return {"key": "hotplug", "title": "DCS keeps looking for newly plugged-in devices",
            "text": "While you fly, DCS checks again and again whether a controller was plugged in. Some players "
                    "see regular short hitches from this; on other PCs it makes no measurable difference.",
            "fix": "Add the line no_device_hotplug = true to Config\\autoexec.cfg in your DCS Saved Games folder "
                   "(create the file if it is not there). Plug in all controllers before starting DCS afterwards."}


def export_twice(profile: Path) -> dict | None:
    text = _text(profile / "Scripts" / "Export.lua")
    if not text:
        return None
    seen, twice = set(), []
    for line in _code(text):
        if re.search(r"\b(dofile|require|loadfile)\b", line):
            key = re.sub(r"\s+", "", line).lower()
            if key in seen and key not in twice:
                twice.append(key)
            seen.add(key)
    if not twice:
        return None
    n = len(twice)
    return {"key": "export_twice", "title": "Export.lua loads the same add-on more than once",
            "text": f"{n} line{'s' if n > 1 else ''} in Scripts\\Export.lua that load{'' if n > 1 else 's'} an add-on "
                    f"script appear{'' if n > 1 else 's'} more than once. Some installers add their line again on "
                    "every update, and the add-on then does its work several times each frame.",
            "fix": "Open Scripts\\Export.lua in a text editor and keep one copy of each repeated line. "
                   "Make a copy of the file first."}


def world_objects(profile: Path) -> dict | None:
    files = [profile / "Scripts" / "Export.lua"]
    try:
        for p in (profile / "Scripts" / "Hooks").iterdir():
            if len(files) >= 60:
                break
            if p.suffix.lower() == ".lua" and p.name.lower() != OWN_HOOK:
                files.append(p)
    except OSError:
        pass
    hit = sorted(p.name for p in files if re.search(r"\bLoGetWorldObjects\s*\(", "\n".join(_code(_text(p) or ""))))
    if not hit:
        return None
    names = ", ".join(hit[:4]) + (" and others" if len(hit) > 4 else "")
    return {"key": "world_objects", "title": "An add-on reads every object in the mission",
            "text": f"{names} in your Scripts folder ask{'s' if len(hit) == 1 else ''} DCS for the full list of objects in the mission "
                    "(LoGetWorldObjects). That call is slow in busy missions, and an add-on that makes it very often "
                    "can cause stutter. The tool cannot tell how often it runs.",
            "fix": "If you see stutter in busy missions, try a flight with that add-on switched off to compare."}


def page_file(ram_gb, entries=None) -> dict | None:
    """entries: the registry's PagingFiles lines; read here when not given."""
    if not ram_gb or ram_gb > 32:
        return None
    if entries is None:
        entries = _paging_files()
    if not entries:
        return None
    for line in entries:
        parts = line.split()
        sizes = [int(x) for x in parts[-2:] if x.isdigit()] if len(parts) >= 3 else []
        if len(sizes) == 2 and sizes[0] > 0 and sizes[0] == sizes[1]:
            return None                    # a fixed size: nothing to say
    return {"key": "page_file", "title": "The Windows page file grows as needed",
            "text": f"This PC has {ram_gb:.0f} GB of memory, and DCS can need more than that in large missions. "
                    "Windows then moves memory to the page file, and with a page file that grows on demand "
                    "the growing itself can cause pauses.",
            "fix": "In Windows, under Advanced system settings > Performance > Virtual memory, a page file with a "
                   "fixed size (the same initial and maximum size) on an SSD avoids the pauses from growing."}


def _paging_files() -> list[str] | None:
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                            r"SYSTEM\CurrentControlSet\Control\Session Manager\Memory Management") as k:
            value, _ = winreg.QueryValueEx(k, "PagingFiles")
        return [str(v) for v in value if str(v).strip()] if isinstance(value, (list, tuple)) else None
    except Exception:
        return None


def parked_cores(profile: Path) -> dict | None:
    """DCS writes "CPU HAS PARKED LOGICAL CORES" to its log at start when Windows has some cores asleep.
    Players with hybrid CPUs (performance and efficiency cores) report stutter with it (#64). DCS starts a
    new dcs.log every time it starts (the old one is zipped), so a hit is from the last start."""
    text = _text(profile / "Logs" / "dcs.log") or ""
    if not re.search(r"cpu has parked logical cores", text, re.I):
        return None
    return {"key": "parked_cores", "title": "DCS reports parked CPU cores",
            "text": "When DCS last started, its log said that Windows had put some CPU cores to sleep "
                    "(core parking). DCS spreads its work over the cores it sees at startup, and some players see "
                    "hitches when work lands on a sleeping core, most of all on CPUs with performance and "
                    "efficiency cores.",
            "fix": "Switch Windows to the High performance (or Ultimate Performance) power plan while you fly, "
                   "then start DCS again and check that the line \"CPU HAS PARKED LOGICAL CORES\" is gone "
                   "from Logs\\dcs.log. On CPUs with efficiency cores, some players also limit DCS to the "
                   "performance cores (Task Manager, Details, Set affinity)."}


def memory_compression(ram_gb, on=None) -> dict | None:
    """on: whether Windows memory compression is switched on; asked here when not given."""
    if not ram_gb or ram_gb > 32:
        return None
    if on is None:
        on = _compression_on()
    if not on:
        return None
    return {"key": "memory_compression", "title": "Windows compresses memory",
            "text": f"This PC has {ram_gb:.0f} GB of memory and Windows memory compression is on. When DCS "
                    "runs short of memory, Windows compresses and unpacks parts of it on the fly, and some "
                    "players see pauses from that in large missions. On PCs that do not run short it costs "
                    "next to nothing. The tool cannot tell how often this PC runs short.",
            "fix": "To try without it: open PowerShell as administrator, run Disable-MMAgent -MemoryCompression "
                   "and restart the PC. Enable-MMAgent -MemoryCompression turns it back on."}


def _parse_bool(out) -> bool | None:
    """The last True/False PowerShell printed, whatever the encoding (a BOM, UTF-16 nulls, a warning line
    before it); anything else is unknown."""
    if isinstance(out, bytes):
        out = out.replace(b"\x00", b"").decode("utf-8", errors="replace")
    found = re.findall(r"\b(true|false)\b", out or "", re.I)
    return found[-1].lower() == "true" if found else None


def _compression_on() -> bool | None:
    try:
        import subprocess
        from . import winproc
        out = winproc.run([winproc.powershell(), "-NoProfile", "-Command", "(Get-MMAgent).MemoryCompression"],
                          capture_output=True, timeout=5,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
        return _parse_bool(out)
    except Exception:
        return None


def frame_limit(options: dict, refresh, in_headset: bool) -> dict | None:
    cap = options.get("graphics.maxFPS")
    if in_headset or not isinstance(cap, (int, float)) or not refresh or cap <= 0 or cap >= refresh:
        return None
    if refresh % cap < 0.5 or options.get("graphics.sync"):
        return None
    return {"key": "frame_limit", "title": "The frame-rate limit does not fit the screen's refresh rate",
            "text": f"DCS is limited to {cap:.0f} FPS on a {refresh:.0f} Hz screen. {cap:.0f} does not divide evenly "
                    f"into {refresh:.0f}, so frames are shown for unequal lengths of time, which can look like "
                    "fine stutter, most of all with head tracking. A screen with variable refresh rate switched on "
                    "does not have this problem.",
            "fix": "If you notice it, pick a limit that divides evenly into the refresh rate, or fly without a limit."}


def checks(profile_dir, info: dict, options: dict, in_headset: bool = False) -> list[dict]:
    """All findings for this PC and DCS profile. A check that fails for any reason is left out."""
    out = []
    try:
        profile = Path(profile_dir)
        refresh = ((info or {}).get("gpu") or {}).get("refresh")
        ram = (info or {}).get("ram_gb")
    except Exception:
        return out
    for fn in (lambda: frame_limit(options, refresh, in_headset), lambda: hotplug(profile),
               lambda: export_twice(profile), lambda: world_objects(profile),
               lambda: page_file(ram), lambda: parked_cores(profile), lambda: memory_compression(ram)):
        try:
            found = fn()
        except Exception:
            found = None
        if found:
            out.append(found)
    return out
