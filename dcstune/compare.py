# DCS Graphics Optimizer - Fox3 Managed Solutions Inc.
# Created 2026-12-30. The optional side-by-side of DLAA, DLSS Quality and DLSS Balanced.
"""The optimizer picks one anti-aliasing and upscaling choice for the player. Some players would rather
see the choices next to each other and decide for themselves. This measures DLAA, DLSS Quality and DLSS
Balanced with every other setting left as the player has it, after the normal test is done, so it can
never change the recommendation. The sharpness slider stays where the player put it: the best value is
taste. Whatever goes wrong here costs a line in the comparison, never the player's report."""
from __future__ import annotations

from . import model as M

NAMES = ("DLAA (native)", "DLSS Quality", "DLSS Balanced")


def rungs() -> list[dict]:
    """The choices compared, best picture first."""
    return [r for name in NAMES for r in M.upscale_ladder("nvidia") if r["name"] == name]


def offered(vendor: str, in_headset: bool) -> bool:
    """vendor: sysinfo.upscaling_vendor, "nvidia" when DLSS can be used. Not in a headset: its frame rate
    moves in refresh steps and its screenshots don't show what the lenses do."""
    return vendor == "nvidia" and not in_headset


def _known(rung: dict, current: dict, out: dict, vendor: str) -> dict | None:
    """A full measurement of exactly this setup that the test already made, if there is one."""
    if M.current_rung(current, vendor)["name"] == rung["name"]:
        return out["before"]
    want = dict(current, **rung["set"])
    for h in out.get("history") or []:
        if not h.get("held_back") and dict(current, **h["changes"]) == want:
            return h["result"]
    return None


def run(current: dict, vendor: str, out: dict, measure, log=print) -> list[dict]:
    """out: optimize.run's result. measure: Bench.measure. Returns one {"name", "yours", "rung", "result"}
    per choice; result is None when that choice could not be measured."""
    from .bench import BenchError
    own = M.current_rung(current, vendor)["name"]
    rows, failed = [], False
    log("Comparing DLAA, DLSS Quality and DLSS Balanced with your other settings unchanged...")
    for rung in rungs():
        result = _known(rung, current, out, vendor)
        if result is not None:
            log(f"  {rung['name']}: already measured in this test.")
        elif not failed:
            log(f"Testing {rung['name']} for the comparison...")
            try:
                result = measure(dict(rung["set"]))
            except BenchError as e:
                failed = True           # DCS did not get through it; don't start it again and again
                log(f"  That run did not finish ({e}). The comparison stops here; your test result is not affected.")
        rows.append({"name": rung["name"], "yours": rung["name"] == own, "rung": rung, "result": result})
    return rows


def shots(rows: list[dict]) -> set[str]:
    """Names of the screenshots the report needs."""
    return {s["shot"] for r in rows if r["result"] for s in (r["result"].get("raw") or r["result"]).get("scenes", [])
            if s.get("shot")}


def for_report(rows: list[dict], current: dict, take) -> list[dict] | None:
    """The part of the report that is saved. take(name) moves a screenshot into the report folder and
    returns its file name. None when there is nothing to compare."""
    from .rate import _render
    out = []
    for r in rows:
        res = r["result"]
        row = {"name": r["name"], "yours": r["yours"], "render": _render(r["rung"], current, None)}
        if res and res.get("avg_fps"):
            files = {s.get("name"): take(s["shot"]) for s in (res.get("raw") or res).get("scenes", []) if s.get("shot")}
            row.update(avg_fps=res["avg_fps"], p1_low_fps=res.get("p1_low_fps"),
                       shots={scene: f for scene, f in files.items() if f})
        out.append(row)
    return out if sum("avg_fps" in r for r in out) >= 2 else None
