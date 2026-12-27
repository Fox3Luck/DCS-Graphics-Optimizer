# DCS Graphics Optimizer - Fox3 Managed Solutions Inc.
# Created 2026-11-17. The player's choice of map and aircraft for the test (beta issue #23).
"""Which map and aircraft the test flies. The default is free content every player has (Caucasus,
Su-25T). A player can pick another map and aircraft they have installed; the same three scenes are
then flown there. Every offered combination is built ahead of time (mission/generate.py --pack) and
shipped packed; this module only unpacks the one that was picked. Nothing is built on the player's PC."""
from __future__ import annotations

import io
import json
import shutil
import tarfile
import zipfile
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MISSION_SRC = ROOT / "mission" / "dcstune_bench.miz"
PACK = ROOT / "mission" / "scenes.tar.xz"
INDEX = ROOT / "mission" / "scenes.json"
DEFAULT = ("caucasus", "Su-25T")


@lru_cache(maxsize=1)
def index() -> dict:
    """What the pack holds; empty when this copy of the tool has no pack."""
    try:
        data = json.loads(INDEX.read_text())
    except (OSError, ValueError):
        return {"maps": {}, "aircraft": {}, "files": []}
    return data if PACK.exists() else {"maps": {}, "aircraft": {}, "files": []}


def valid(pick) -> tuple[str, str] | None:
    """The pick as (map, aircraft) when the pack has that combination, else None (= the default test)."""
    if not (isinstance(pick, (list, tuple)) and len(pick) == 2 and all(isinstance(x, str) for x in pick)):
        return None
    pick = (pick[0], pick[1])
    entry = index()["maps"].get(pick[0])
    if pick == DEFAULT or not entry or pick[1] not in entry["aircraft"]:
        return None
    return pick


def busy_ok(pick) -> bool:
    """Is there a busy-airfield version of this pick's test (issues #23, #35)? None = the default pair."""
    pick = valid(pick) or DEFAULT
    return pick[1] in ((index()["maps"].get(pick[0]) or {}).get("busy") or [])


def label(pick) -> str:
    """How the window and the report name a pick: 'F-14B over Syria (Beirut)'."""
    pick = valid(pick) or DEFAULT
    idx = index()
    plane = (idx["aircraft"].get(pick[1]) or {}).get("label") or pick[1]
    where = (idx["maps"].get(pick[0]) or {}).get("label") or "Caucasus (Batumi)"
    return f"{plane} over {where}"


def _has_folder(parent: Path, names: list[str]) -> bool:
    try:
        there = {p.name.lower() for p in parent.iterdir() if p.is_dir()}
    except OSError:
        return False
    return any(n.lower() in there for n in names)


def switched_off(profile_path) -> set[str]:
    """Modules the player switched off in DCS's module manager (lower case). DCS will not load a
    mission on a map that is switched off: on the test PC the South Atlantic map was installed but
    switched off, and DCS refused to host the test there."""
    import re
    try:
        text = (Path(profile_path) / "Config" / "pluginsEnabled.lua").read_text(errors="replace")
    except (OSError, TypeError):
        return set()
    return {name.lower() for name in re.findall(r'\["([^"]+)"\]\s*=\s*false', text)}


def installed(install_root, profile_path=None) -> dict:
    """The maps and aircraft from the pack that this DCS install has, as lists of {key, label}.
    The default map and the free aircraft are always listed. A map the player switched off in the
    module manager is left out. (An aircraft that is switched off still works: the test only films
    it from outside, flown by the computer.)"""
    idx, root = index(), Path(install_root) if install_root else None
    off = switched_off(profile_path)
    maps, planes = [], []
    for key, m in idx["maps"].items():
        if key != DEFAULT[0] and m["folder"].lower() in off:
            continue
        if key == DEFAULT[0] or (root and _has_folder(root / "Mods" / "terrains", [m["folder"]])):
            maps.append({"key": key, "label": m["label"]})
    for key, a in idx["aircraft"].items():
        if key == DEFAULT[1] or (root and _has_folder(root / "Mods" / "aircraft", a["folders"])):
            planes.append({"key": key, "label": a["label"]})
    return {"maps": maps, "aircraft": planes}


CITY_GROUP, CITY_UNIT = "TUNE-CITY", "TUNE-CITY-1"      # the low pass over the town, flown by the computer
COCKPIT_GROUP, COCKPIT_UNIT = "TUNE-COCKPIT", "TUNE-COCKPIT-1"      # the same pass with the player in the seat


def _plugin_names(plane: dict, key: str) -> set[str]:
    """How DCS's module manager may name this aircraft: 'Su-25T by Eagle Dynamics' for the folder
    Su-25T. Compared without spaces, dashes and case."""
    import re
    return {re.sub(r"[^a-z0-9]", "", n.lower()) for n in [key, plane.get("label") or "", *(plane.get("folders") or [])] if n}


def cockpit_ok(pick, profile_path=None) -> bool:
    """Can the cockpit scene (#71) be flown with this pick? The player sits in the test aircraft and
    it flies the low pass by itself, hands off. A helicopter does not stay in the air that way, and
    an aircraft the player switched off in the module manager can be filmed but not entered (on the
    test PC the Su-25T was switched off: single player then shows the map instead of the cockpit).
    The module manager's names are not the folder names, so this is a best guess; the test itself
    checks that the player really is in the seat."""
    import re
    pick = valid(pick) or DEFAULT
    plane = index()["aircraft"].get(pick[1]) or {}
    if plane.get("helicopter"):
        return False
    names = _plugin_names(plane, pick[1])
    for off in switched_off(profile_path):
        if re.sub(r"[^a-z0-9]", "", off.split(" by ")[0]) in names:
            return False
    return True


def cockpit_mission(miz: bytes, delay: int = 0, higher: int = 0) -> bytes:
    """The same mission with one more aircraft: a copy of the low-pass aircraft that is the player's
    (#71), so single player starts in its cockpit, in the air, with no click. The computer's own
    low-pass aircraft appears `delay` seconds later (the length of the cockpit scene), so the outside
    scenes that follow are flown and filmed exactly as in a test without the cockpit scene.
    The player's copy starts, and has its route, `higher` meters above the low pass: some aircraft
    sink when nobody flies them and need the room (#79).
    Raises ValueError when the mission is not built the way the test missions are."""
    import re
    src = zipfile.ZipFile(io.BytesIO(miz))
    text = src.read("mission").decode("utf-8")
    if text.count(f'["name"]="{CITY_GROUP}",') != 1 or text.count(f'["name"]="{CITY_UNIT}",') != 1 \
            or '"Player"' in text or '"Client"' in text or COCKPIT_GROUP in text:
        raise ValueError("test mission has no single low-pass aircraft to copy")
    # The mission file is written one value per line, indented with tabs; a list entry is "[n]=" on
    # one line, "{" on the next, and closes with "}," (or "}" for the last entry) at the same depth.
    lines = text.split("\n")
    name_at = lines.index(next(l for l in lines if l.strip() == f'["name"]="{CITY_GROUP}",'))
    first = next((i for i in range(name_at, 0, -1) if re.fullmatch(r"\t+\[\d+\]=", lines[i])), None)
    if first is None or lines[first + 1].strip() != "{":
        raise ValueError("test mission: low-pass group not found")
    tabs = lines[first][:len(lines[first]) - len(lines[first].lstrip("\t"))]
    last = next((i for i in range(name_at, len(lines)) if lines[i] in (tabs + "},", tabs + "}")), None)
    end_list = next((i for i in range(name_at, len(lines)) if lines[i] in (tabs[:-1] + "},", tabs[:-1] + "}")), None)
    if last is None or end_list is None or end_list < last or lines[end_list - 1] != tabs + "}":
        raise ValueError("test mission: low-pass group has no end")
    block = lines[first:last + 1]
    joined = "\n".join(block)
    own_id = [i for i, l in enumerate(block) if re.fullmatch(re.escape(tabs) + r'\t\["groupId"\]=\d+,', l)]
    if len(own_id) != 1 or joined.count('["unitId"]=') != 1 or joined.count('["skill"]="') != 1 \
            or joined.count('["start_time"]=0,') != 1:
        raise ValueError("test mission: low-pass group is not a single aircraft")
    siblings = [int(l.strip()[1:-2]) for l in lines[first:end_list] if l.startswith(tabs + "[") and re.fullmatch(r"\t+\[\d+\]=", l)
                and len(l) - len(l.lstrip("\t")) == len(tabs)]
    gid = max(int(x) for x in re.findall(r'\["groupId"\]=(\d+)', text)) + 1
    uid = max(int(x) for x in re.findall(r'\["unitId"\]=(\d+)', text)) + 1
    # Only the group's own number changes: some aircraft carry other values with the same name inside
    # (datalink settings of the A-10C, for example).
    mine = "\n".join(block[:own_id[0]] + [f'{tabs}\t["groupId"]={gid},'] + block[own_id[0] + 1:])
    mine = re.sub(r'\["unitId"\]=\d+', f'["unitId"]={uid}', mine)
    mine = re.sub(r'\["skill"\]="[^"]*"', '["skill"]="Player"', mine)
    mine = mine.replace(f'["name"]="{CITY_UNIT}",', f'["name"]="{COCKPIT_UNIT}",').replace(
        f'["name"]="{CITY_GROUP}",', f'["name"]="{COCKPIT_GROUP}",').split("\n")
    if higher:
        mine = [re.sub(r'^(\t+\["alt"\]=)(-?\d+(?:\.\d+)?),$', lambda m: f"{m[1]}{float(m[2]) + int(higher):g},", l) for l in mine]
    mine[0], mine[-1] = f"{tabs}[{max(siblings) + 1}]=", tabs + "}"        # appended as the last entry of the list
    later = joined.replace('["start_time"]=0,', f'["start_time"]={max(0, int(delay))},').split("\n")
    lines[first:last + 1] = later
    lines[end_list - 1] = tabs + "},"                      # the entry that was last gets its comma
    lines[end_list:end_list] = mine
    text = "\n".join(lines)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for n in src.namelist():
            z.writestr(n, text.encode("utf-8") if n == "mission" else src.read(n))
    return buf.getvalue()


def write_mission(pick, dst: Path, busy: bool = False, cockpit: bool = False, delay: int = 0) -> tuple[str, str]:
    """Put the mission for this pick at dst and return the pick that was really used. Anything the
    pack does not hold falls back to the default mission, so a test can always run. With busy, the
    version with the busy airfield is written; ask busy_ok() first, there is no fallback for it.
    With cockpit, a copy of the low-pass aircraft is the player's (ask cockpit_ok() first) and
    the computer's own appears `delay` seconds later."""
    used = _write_mission(pick, dst, busy)
    if cockpit:
        Path(dst).write_bytes(cockpit_mission(Path(dst).read_bytes(), delay))
    return used


def _write_mission(pick, dst: Path, busy: bool = False) -> tuple[str, str]:
    pick = valid(pick)
    if busy and not busy_ok(pick):
        raise ValueError("no busy version of this test")
    if pick or busy:
        pick = pick or DEFAULT
        prefix = f"{pick[0]}/{pick[1]}{'+busy' if busy else ''}/"
        files = {}
        with tarfile.open(PACK, "r:xz") as tar:
            for item in tar:
                if item.name.startswith(prefix):
                    files[item.name[len(prefix):]] = tar.extractfile(item).read()
                elif files:
                    break                        # members of one mission sit together
        if set(files) == set(index()["files"]):
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
                for name in index()["files"]:
                    z.writestr(name, files[name])
            Path(dst).write_bytes(buf.getvalue())
            return pick
    shutil.copyfile(MISSION_SRC, dst)
    return DEFAULT
