# DCS Graphics Optimizer - Fox3 Managed Solutions Inc.
# Created 2026-11-10. Searches for the best-looking settings that hold the frame-rate goal.
"""Pick the best-looking settings that hold the frame-rate target.

``choose`` is a pure search over the model. ``run`` drives real benchmark runs through
a ``measure(changes) -> summary`` callable, so it can be tested with a fake.
"""
from __future__ import annotations

import copy

from . import model as M
from . import vr as V

VRAM_BUDGET = 0.90          # of the card
HIT_MARGIN = 0.95           # measured 1% low must reach this share of target (run-to-run noise is ~3-6%)
MAX_CONFIRM_RUNS = 4
AIM_ABOVE = 1.04            # plan for a little more than the goal; real runs land a few percent either side
MIN_GAIN = 0.03             # share of maximum image quality a change must add to be worth recommending
# When the goal is out of reach (#70): the percent of 1% low a setup must gain for each point of image
# quality (percent of maximum) it gives up, to be offered at all. Smoothness takes whatever is fastest.
FAIR_TRADE = {"smooth": 0.0, "balanced": 0.5, "quality": 1.0}


def fair_rate(mode: str, low: float, goal: float) -> float:
    """The price for this player: the further their frame rate is below the goal, the more a frame is
    worth, so less gain is asked for each point of picture (at 17 FPS against a goal of 60, take the frames)."""
    return FAIR_TRADE[mode] * min(1.0, low / goal if goal else 1.0)


MIN_FALLBACK_GAIN = 0.03    # a setup must lift the 1% low by more than this share to count as smoother at all
MAX_FALLBACK_RUNS = 2       # extra DCS runs spent looking for a fair middle step
FALLBACK_STEPS = 8          # frame-rate steps tried between the smoothest setup measured and the player's own


def config_changes(config: dict, rung: dict) -> dict:
    out = dict(config)
    out.update(rung["set"])
    return out


def choose(mdl: M.Model, target_fps: float, vram_total_mb: float, low_ratio: float = 0.75,
           max_q: float | None = None):
    """For each anti-aliasing/upscaling rung, start from everything at minimum and keep
    taking the setting upgrade with the most quality per millisecond that still fits;
    then keep the rung whose result looks best overall.
    low_ratio = (1% low fps) / (model fps); the budget is set on 1% lows.
    max_q: never go past this picture quality (a step between a setup that held the goal and one
    that did not, so the search moves gradually instead of jumping between extremes).
    Returns (config, rung, feasible)."""
    budget_ms = 1000.0 / target_fps * low_ratio
    vram_budget = vram_total_mb * VRAM_BUDGET if vram_total_mb else float("inf")
    ladder = M.upscale_ladder(mdl.vendor)

    def cfg(idx):
        return {s["key"]: s["levels"][idx[s["key"]]]["v"] for s in M.SETTINGS}

    def fits(idx, rung):
        c = cfg(idx)
        return (mdl.frame_ms(c, rung) <= budget_ms and mdl.vram_mb(c, rung) <= vram_budget
                and (max_q is None or mdl.quality(c, rung) <= max_q))

    best = None
    for rung in ladder:
        idx = {s["key"]: 0 for s in M.SETTINGS}
        if not fits(idx, rung):
            continue
        while True:
            base_ms, base_q = mdl.frame_ms(cfg(idx), rung), mdl.quality(cfg(idx), rung)
            step = None
            for s in M.SETTINGS:
                key = s["key"]
                if idx[key] + 1 >= len(s["levels"]):
                    continue
                trial = dict(idx)
                trial[key] += 1
                if not fits(trial, rung):
                    continue
                dq = mdl.quality(cfg(trial), rung) - base_q
                if dq <= 0:
                    continue
                value = dq / max(mdl.frame_ms(cfg(trial), rung) - base_ms, 1e-3)
                if step is None or value > step[0]:
                    step = (value, key)
            if step is None:
                break
            idx[step[1]] += 1
        q = mdl.quality(cfg(idx), rung)
        if best is None or q > best[0]:
            best = (q, cfg(idx), rung)
    if best is None:   # nothing holds the target: everything at minimum, fastest rung
        return cfg({s["key"]: 0 for s in M.SETTINGS}), ladder[-1], False
    return best[1], best[2], True


# What the player asked for. A goal above the lowest step is only used if it leaves at least
# this share of the best possible image quality; otherwise the next lower frame rate is tried.
# In a headset smoothness matters more (a missed frame is felt, not just seen), so VR is lower.
MODES = {
    "smooth":   {"label": "Smoothness", "flat": 0.5,  "vr": 0.4},
    "balanced": {"label": "Balanced",   "flat": 0.8,  "vr": 0.5},
    "quality":  {"label": "Quality",    "flat": 0.9,  "vr": 0.65},
}
DEFAULT_MODE = "balanced"
FLAT_QUALITY_FLOOR = MODES[DEFAULT_MODE]["flat"]
VR_QUALITY_FLOOR = MODES[DEFAULT_MODE]["vr"]


def pick_target(mdl: M.Model, display_target: int, vram_total_mb: float, low_ratio: float,
                steps: list[int] | None = None, mode: str = DEFAULT_MODE, current_low: float = 0) -> int:
    """Automatic goal. Prefer the display's refresh rate, but if holding it would strip
    the image too far, settle for a lower smooth rate instead.
    On a monitor the bar is high: a player on a fast screen with a mid-range card would
    otherwise be told to give up a lot of picture for a few frames (beta feedback, #12).
    steps: the rates to fall back through (a VR headset's own refresh rates, then half the
    lowest one). In a headset frame rate comes first (VR beta feedback, #30: a player holding
    72 of 90 was given settings for 45 and lost over 20 FPS). So in VR the goal is never below
    the rate the player's settings already hold, and half rate is only the goal when not even
    the lowest settings can hold one of the headset's real refresh rates."""
    floor = MODES[mode]["vr" if steps else "flat"]
    top = M.max_quality(mdl.vendor)
    if not steps:
        steps = [t for t in (display_target, 90, 72, 60) if t <= display_target]
        for t in steps:
            config, rung, feasible = choose(mdl, t, vram_total_mb, low_ratio)
            if feasible and mdl.quality(config, rung) >= floor * top:
                return t
        return steps[-1]
    steps = [t for t in steps if t <= display_target] or [display_target]
    full, half = (steps[:-1], steps[-1]) if len(steps) > 1 else (steps, None)
    held = max((t for t in full if current_low >= t * HIT_MARGIN), default=None)
    if held is not None:
        full = [t for t in full if t >= held]
    feasible_full = []
    for t in full:
        config, rung, feasible = choose(mdl, t, vram_total_mb, low_ratio)
        if feasible and mdl.quality(config, rung) >= floor * top:
            return t
        if feasible:
            feasible_full.append(t)
    if feasible_full:
        return feasible_full[-1]          # the lowest real refresh rate the headset can hold
    if held is not None:
        return held
    return half if half is not None else full[-1]


def summarize(result: dict) -> dict:
    """Collapse a benchmark result into the numbers the optimizer steers by:
    the worst scene's 1% low, and the mean of scene averages."""
    scenes = result["scenes"]
    return {"p1_low_fps": min(s["p1_low_fps"] for s in scenes),
            "avg_fps": sum(s["avg_fps"] for s in scenes) / len(scenes),
            "vram_peak_mb": result.get("vram_peak_mb"),
            "scenes": scenes}


def headset_fps(result: dict, hz: float) -> float:
    """What a setup really manages in a headset, read through the refresh steps.
    In a headset each frame waits for the next refresh, so DCS only ever shows hz, hz/2, hz/3 ...
    (2026-11-20, Crystal Light at 90 Hz with motion smoothing off: 90, 29, 13 FPS and nothing in
    between). A setup that really draws 40 frames a second shows 30. How busy the graphics card
    was tells the difference: at 30 shown and 75% busy, it could draw about 38."""
    shown = result["avg_fps"]
    if shown <= 0:
        return shown
    busy = [s.get("gpu_busy") for s in result.get("scenes") or [] if s.get("gpu_busy") is not None]
    steps = max(1, round(hz / shown))
    if busy:
        est = shown * BUSY_FULL / max(sum(busy) / len(busy), 25.0)
    else:
        est = shown * AT_CAP_HEADROOM if steps < 2 else shown
    upper = hz / (steps - 1) * 0.99 if steps >= 2 else hz * 2   # it did not make the next refresh up
    return max(shown, min(est, upper))


def held_back(result: dict) -> bool:
    """A headset run that is not a real measurement: every scene flat at the same slow rate, 1% lows equal
    to the average. VR runtimes hold a game to a fixed slow rate when it loses the headset's focus (Crystal
    Light, 2026-11-20: DLSS Performance measured exactly 13 FPS in all three scenes, where it had held a
    locked 90 earlier)."""
    scenes = result.get("scenes") or []
    if len(scenes) < 2:
        return False
    avgs = [s["avg_fps"] for s in scenes]
    flat = max(avgs) - min(avgs) <= max(0.5, 0.02 * max(avgs))
    no_dips = all(s["p1_low_fps"] >= 0.95 * s["avg_fps"] for s in scenes)
    return flat and no_dips and max(avgs) < 30


MAX_FIRST_CHECKS = 2     # how often a test may measure the player's settings again to question the first run
SUSPECT_FIRST = 1.15     # a setup at least as heavy as the player's own, this much faster: the first run was off
SUSPECT_FIRST_LOW = 1.25 # the player's own settings measured again with a 1% low this much better: the first run
                         # held a hitch (1.0.5 tests: a cold first run at 37 and 48 FPS, then 68 to 77). 1% lows
                         # vary more than averages, so the bar is higher; never in a headset, where 1% lows
                         # jump between refresh steps.


class _FirstRunOff(Exception):
    """The first measurement of the player's settings was too slow; carries the repeat (#75)."""
    def __init__(self, first: dict, again: dict, measured: dict, disturbed: bool, costs_done: bool):
        self.first, self.again = first, again
        # What a thorough test already paid for: each setting's cost, measured as a difference inside one
        # DCS start, so it does not depend on the slow first run and is not measured twice.
        self.measured, self.disturbed, self.costs_done = measured, disturbed, costs_done


def no_lighter(config: dict, rung: dict, current: dict, cur_rung: dict) -> bool:
    """Is this setup at least as heavy as the player's own: the same anti-aliasing and upscaling, and no
    setting below the player's level? Such a setup cannot honestly be clearly faster."""
    if rung["name"] != cur_rung["name"] or rung.get("render_scale") != cur_rung.get("render_scale"):
        return False
    for st in M.SETTINGS:
        key = st["key"]
        if key in config and M.level_index(st, config[key]) < M.level_index(st, current.get(key)):
            return False
    return True


def run(mdl: M.Model, current: dict, vendor: str, target_fps: float, vram_total_mb: float,
        measure, full: bool = False, log=print, measure_fast=None, measure_batch=None,
        steps: list[int] | None = None, extra: dict | None = None, mode: str = DEFAULT_MODE,
        fps_cap: float | None = None, vr_hz: float | None = None) -> dict:
    """The test. See _run for the arguments.

    The first DCS run measures the player's own settings, and everything after is judged against it.
    When something else slows the PC during just that run, a later setup that is at least as heavy
    measures clearly faster (#75: 64 FPS, then 97 for the same settings; the report recommended the
    player's own settings as an improvement). Then the player's settings are measured again, and if
    the repeat confirms it, the search starts over from the repeat. The search restarts once at most;
    the costs a thorough test measured are kept."""
    kw = dict(measure_fast=measure_fast, measure_batch=measure_batch, steps=steps, extra=extra, mode=mode,
              fps_cap=fps_cap, vr_hz=vr_hz)
    start = copy.deepcopy(mdl.__dict__)               # the model before the first run taught it anything
    try:
        return _run(mdl, current, vendor, target_fps, vram_total_mb, measure, full, log, **kw)
    except _FirstRunOff as off:
        mdl.__dict__.clear()                          # nothing of the aborted search stays in the model
        mdl.__dict__.update(start)
        if off.costs_done:
            mdl.measured = off.measured
        out = _run(mdl, current, vendor, target_fps, vram_total_mb, measure, full, log,
                   _before=off.again, _costs_done=off.costs_done, _disturbed=off.disturbed, **kw)
        out["remeasured"] = {"avg_first": round(off.first["avg_fps"]), "low_first": round(off.first["p1_low_fps"]),
                             "avg": round(off.again["avg_fps"]), "low": round(off.again["p1_low_fps"])}
        return out


def _run(mdl: M.Model, current: dict, vendor: str, target_fps: float, vram_total_mb: float,
         measure, full: bool = False, log=print, measure_fast=None, measure_batch=None,
         steps: list[int] | None = None, extra: dict | None = None, mode: str = DEFAULT_MODE,
         fps_cap: float | None = None, vr_hz: float | None = None, _before: dict | None = None,
         _costs_done: bool = False, _disturbed: bool = False) -> dict:
    """fps_cap: the frame-rate limit the test runs under (bench.fps_cap), when there is one.
    vr_hz: the headset's refresh rate when the test runs in a headset (results come in refresh steps).
    current: the player's flat options. measure(changes|None) -> summarize()d result
    (None = benchmark the player's settings untouched).
    steps: goals to fall back through (VR). extra: changes that are part of every
    candidate whatever the search picks (VR: pixel density 1.0, effects that break in a headset)."""
    cur_rung = M.current_rung(current, vendor)
    if vr_hz:
        plain_measure = measure

        def measure(changes):
            r = plain_measure(changes)
            if r.get("headset_slept"):          # already measured twice (bench.measure)
                return dict(r, held_back=True)
            if held_back(r):
                log(f"  The headset held DCS to a fixed {r['avg_fps']:.0f} FPS in every scene (it does that when "
                    "DCS loses the headset's focus), so that wasn't a real measurement. Measuring again...")
                r = plain_measure(changes)
                if r.get("headset_slept"):
                    return dict(r, held_back=True)
                if held_back(r):
                    log("  Same again. Leaving this setup out. If this keeps happening, close other VR programs "
                        "and overlays and keep the headset awake.")
                    r = dict(r, held_back=True)
            return r
    if _before is None:
        log("Measuring your current settings...")
    before = _before or measure(None)
    checks_left = 0 if _before is not None else MAX_FIRST_CHECKS       # the repeat is not questioned again
    costs_done = _costs_done

    def check_first(config, rung, after):
        """A setup at least as heavy as the player's own came out clearly faster: measure the player's
        settings again, and start over from the repeat if it agrees (#75)."""
        nonlocal checks_left
        if checks_left <= 0 or after.get("held_back") or before.get("held_back") or at_cap(before):
            return
        if not no_lighter(config, rung, current, cur_rung) or after["avg_fps"] < before["avg_fps"] * SUSPECT_FIRST:
            return
        checks_left -= 1
        log(f"  That setup is no lighter than your own settings, yet it ran at {after['avg_fps']:.0f} FPS where "
            f"yours measured {before['avg_fps']:.0f}. Something else may have slowed the PC during the first run. "
            "Measuring your current settings again...")
        again = measure(None)
        if not again.get("held_back") and again["avg_fps"] >= before["avg_fps"] * SUSPECT_FIRST:
            log(f"  Confirmed: your settings now measure {again['avg_fps']:.0f} FPS. The first run is set aside "
                "and the test continues from this one.")
            raise _FirstRunOff(before, again, copy.deepcopy(mdl.measured), disturbed, costs_done)
        log("  The repeat matches the first run, so it stands.")
    low_ratio = max(0.4, min(0.95, before["p1_low_fps"] / before["avg_fps"]))
    if vr_hz:
        # 1% lows in a headset are refresh steps too (one late frame shows as a whole extra refresh);
        # don't let them shrink the budget below what smooth play needs.
        low_ratio = max(low_ratio, VR_LOW_RATIO)
    at_cap = lambda r: bool(fps_cap) and r["avg_fps"] >= fps_cap * AT_CAP

    def learned_fps(r):
        if vr_hz:
            return headset_fps(r, vr_hz)
        return r["avg_fps"] * (AT_CAP_HEADROOM if at_cap(r) else 1)
    mdl.calibrate(current, cur_rung, learned_fps(before), before.get("vram_peak_mb"))
    if at_cap(before):
        # The true speed is somewhere above the limit. The search below still works: a candidate
        # that measures under the limit re-anchors the model on a real number.
        log(f"Your current settings reach the test's limit of {fps_cap:.0f} FPS, so this PC has room for more "
            "picture quality.")

    disturbed = _disturbed
    if full and not costs_done:
        disturbed = _measure_costs(mdl, current, cur_rung, before, measure, measure_fast, log, measure_batch,
                                   fps_cap)
        costs_done = True
    elif full:
        # The search started over (#75) and the costs are already measured: anchor the model on the
        # repeat exactly as the cost pass does on its baseline.
        mdl.calibrate(current, cur_rung, before["avg_fps"])
    display_target = target_fps
    if mode not in MODES:
        raise ValueError(f"unknown mode {mode!r}")
    if vr_hz:
        # A headset at a given refresh rate only ever shows that rate divided by a whole number (90, 45,
        # 30 at 90 Hz). Goals from its other refresh modes (72, or 36 = half of 72) can't be met while it
        # runs at 90: the search used to chase 36, measure 30 and give up on all but the lowest settings
        # (Crystal Light, 2026-11-20). So the goals are the running rate and half of it.
        hz = round(vr_hz)
        reachable = [t for t in (steps or []) if t <= hz and abs(hz / max(1, round(hz / t)) - t) < 0.5]
        if not reachable:
            reachable = [hz]
        if len(reachable) == 1 and reachable[0] == hz:
            reachable.append(round(hz / 2))     # pick_target's last step is the half-rate fallback
        steps = reachable
        display_target = min(display_target, hz)
    target_fps = pick_target(mdl, display_target, vram_total_mb, low_ratio, steps, mode,
                             current_low=before["p1_low_fps"])
    if target_fps < display_target:
        log(f"Holding {display_target} FPS would cost too much image quality for the "
            f"{MODES[mode]['label']} choice on this PC; aiming for {target_fps}.")

    cur_hits = before["p1_low_fps"] >= target_fps * HIT_MARGIN
    need = target_fps if cur_hits else target_fps * HIT_MARGIN     # what a candidate must measure
    history, best = [], None
    for attempt in range(1, MAX_CONFIRM_RUNS + 1):
        # Between a setup that held the goal and a better-looking one that did not, try halfway in picture
        # quality instead of trusting the model's jump (2026-11-20, Crystal Light: "everything lowest" held
        # 90, the model's next pick showed 29, and the search fell back to everything lowest).
        real = [h for h in history if not h.get("held_back")]
        hits = [h["quality"] for h in real if h["hit"]]
        misses = [h["quality"] for h in real if not h["hit"] and (not hits or h["quality"] > max(hits))]
        max_q = (max(hits) + min(misses)) / 2 if hits and misses else None
        if max_q is None:
            config, rung, feasible = choose(mdl, target_fps * AIM_ABOVE, vram_total_mb, low_ratio)
        else:   # the best-looking setup up to halfway, whatever the model predicts for it
            config, rung, _ = choose(mdl, 1.0, vram_total_mb, low_ratio, max_q)
            feasible = True
        if max_q is not None and config_changes(config, rung) in [h["changes"] for h in history]:
            break                                       # nothing new between the two: done
        changes = config_changes(config, rung)
        changes.update(extra or {})
        if history and changes == history[-1]["changes"]:
            break
        log(f"Testing candidate {attempt} ({rung['name']})...")
        after = measure(changes)
        entry = {"changes": changes, "rung": rung["name"], "result": after,
                 "quality": mdl.quality(config, rung), "feasible": feasible,
                 "hit": after["p1_low_fps"] >= need}
        history.append(entry)
        if after.get("held_back"):
            entry["hit"], entry["held_back"] = False, True
            continue                            # not a measurement: nothing to learn from it
        check_first(config, rung, after)
        if entry["hit"] and (best is None or entry["quality"] > best["quality"]):
            best = entry
        # learn from the miss/overshoot and try again. A setup that sat at the frame-rate limit (in a
        # headset: its refresh rate) only says "at least this fast": the model learns a bit more than
        # that and the next try looks better instead of stopping on a needlessly plain setup (2026-11-20,
        # Crystal Light: everything on lowest held a locked 90 FPS with the card 70% busy).
        capped = at_cap(after)
        mdl.calibrate(config, rung, learned_fps(after), after.get("vram_peak_mb"))
        low_ratio = max(0.4, min(0.95, after["p1_low_fps"] / after["avg_fps"]))
        if vr_hz:
            low_ratio = max(low_ratio, VR_LOW_RATIO)
        if capped and entry["hit"]:
            log(f"  That setup reached the limit of {fps_cap:.0f} FPS, so this PC has room for a better picture; "
                "trying one.")
            continue
        if entry["hit"] and after["p1_low_fps"] < target_fps * 1.12:
            break
        if not feasible and attempt >= 2:
            break
    if checks_left == MAX_FIRST_CHECKS and not before.get("held_back") and not at_cap(before):
        # Nothing has questioned the first run so far, and on a PC that needs lighter settings nothing
        # could: every setup tried was lighter than the player's own (#75). One short run of the
        # player's settings settles it. A short run is not an exact match for a full one, so it only
        # decides whether a full repeat is worth its time.
        checks_left -= 1
        # In a headset the full run is used: only it retries a result the headset held back, and its
        # numbers are the kind the first run's are. Then the check is its own repeat.
        full_check = bool(vr_hz) or measure_fast is None
        log("Checking your current settings once more" + ("..." if full_check else " (short run)..."))
        quick = measure(None) if full_check else measure_fast(None)

        def faster(r):
            return r["avg_fps"] >= before["avg_fps"] * SUSPECT_FIRST

        def smoother(r):
            return (not vr_hz and before.get("p1_low_fps", 0) > 0
                    and r.get("p1_low_fps", 0) >= before["p1_low_fps"] * SUSPECT_FIRST_LOW)

        if not quick.get("held_back") and (faster(quick) or smoother(quick)):
            if full_check:
                again = quick
            else:
                what = "clearly faster" if faster(quick) else "clearly smoother in its worst moments"
                log(f"  The short run was {what} than the first run. Something else may have slowed the "
                    "PC then. Measuring your current settings again in full to be sure...")
                again = measure(None)
            if not again.get("held_back") and (faster(again) or smoother(again)):
                if faster(again):
                    log(f"  Confirmed: your settings measure {again['avg_fps']:.0f} FPS, where the first run showed "
                        f"{before['avg_fps']:.0f}. The first run is set aside and the test continues from this one.")
                else:
                    log(f"  Confirmed: your settings hold {again['p1_low_fps']:.0f} FPS in the worst moments, where the "
                        f"first run showed {before['p1_low_fps']:.0f}. The first run is set aside and the test "
                        "continues from this one.")
                raise _FirstRunOff(before, again, copy.deepcopy(mdl.measured), disturbed, costs_done)
            log("  The full repeat did not confirm that, so the first run stands.")
    cur_quality = mdl.quality(current, cur_rung)
    # When the player's settings already hold the goal, only replace them with something
    # that is clearly better looking AND holds the goal outright (no noise allowance):
    # otherwise the "recommendation" would be a sideways or downward step.
    clearly_better = (best is not None
                      and best["quality"] >= cur_quality + MIN_GAIN * M.max_quality(vendor)
                      and best["result"]["p1_low_fps"] >= need)
    keep_current = cur_hits and not clearly_better
    traded = out_of_reach = None
    if best is None and not cur_hits and history:
        # Nothing holds the goal. Offer something smoother than what the player has, but only at a fair
        # price in picture quality for the mode they chose (#70: two headset players were told to go from
        # 72% and 94% of maximum picture to 13% for 5 and 10 FPS).
        top = M.max_quality(vendor)
        low0 = before["p1_low_fps"]
        real = [e for e in history if not e.get("held_back")]
        rate = fair_rate(mode, low0, target_fps)

        def trade(low, quality):
            """(share of the 1% low gained, picture points given up, fair for this mode?)"""
            gain = (low / low0 - 1) * 100 if low0 else 0.0
            lost = max(0.0, (cur_quality - quality) / top * 100)
            return gain, lost, gain > MIN_FALLBACK_GAIN * 100 and gain >= rate * lost

        fair = [e for e in real if trade(e["result"]["p1_low_fps"], e["quality"])[2]]
        if FAIR_TRADE[mode] == 0:
            if fair:                    # Smoothness: the fastest setup measured, whatever it costs in picture
                best = max(fair, key=lambda e: e["result"]["p1_low_fps"])
        elif low0 > 0 and real and max(e["result"]["p1_low_fps"] for e in real) > low0 * (1 + MIN_FALLBACK_GAIN):
            # The smoothest setup measured is usually everything on lowest. Look for the step in between
            # that buys the most frame rate at a fair price, and measure it before offering it.
            floor_low = max(e["result"]["p1_low_fps"] for e in real)
            ruled_out = [e["changes"] for e in history if e not in fair]    # measured already, and not a fair price
            runs_left = MAX_FALLBACK_RUNS
            while runs_left:
                # Walk from the player's own frame rate toward the smoothest setup, one step at a time, and
                # keep each step only while it still pays for the picture it gives up. That stops at the knee:
                # the last few frames before the floor are the ones that cost the most picture.
                pick, ref_low, ref_q = None, low0, cur_quality
                for i in range(FALLBACK_STEPS):
                    t = low0 * 1.04 + (floor_low - low0 * 1.04) * i / (FALLBACK_STEPS - 1)
                    config, rung, feasible = choose(mdl, t, vram_total_mb, low_ratio)
                    if not feasible:
                        break
                    q = mdl.quality(config, rung)
                    step_gain = (t - ref_low) / low0 * 100
                    step_lost = max(0.0, (ref_q - q) / top * 100)
                    changes = dict(config_changes(config, rung), **(extra or {}))
                    if changes in ruled_out:
                        continue
                    if step_gain >= rate * step_lost and trade(t, q)[2]:
                        pick, ref_low, ref_q = (config, rung, changes), t, q
                if pick is None:
                    break
                config, rung, changes = pick
                known = [h for h in fair if h["changes"] == changes]
                if known:               # the walk ended on a setup already measured at a fair price: no new run
                    best = known[0]
                    break
                runs_left -= 1
                log(f"{target_fps} FPS is out of reach here. Testing a middle step ({rung['name']}) that keeps "
                    "more of the picture...")
                after = measure(changes)
                entry = {"changes": changes, "rung": rung["name"], "result": after,
                         "quality": mdl.quality(config, rung), "feasible": False, "hit": False, "fallback": True}
                history.append(entry)
                ruled_out.append(changes)
                if after.get("held_back"):
                    entry["held_back"] = True
                    continue
                if trade(after["p1_low_fps"], entry["quality"])[2]:
                    best = entry
                    break
                mdl.calibrate(config, rung, learned_fps(after), after.get("vram_peak_mb"))
                low_ratio = max(0.4, min(0.95, after["p1_low_fps"] / after["avg_fps"]))
                if vr_hz:
                    low_ratio = max(low_ratio, VR_LOW_RATIO)
            if best is None and fair:   # no middle step held up when measured; the smoothest one is still a fair price
                best = max(fair, key=lambda e: e["result"]["p1_low_fps"])
        real = [e for e in history if not e.get("held_back")]
        if best is not None:
            gain, lost, _ = trade(best["result"]["p1_low_fps"], best["quality"])
            traded = {"points": max(1, round(lost)) if lost > 0 else 0,
                      "low_before": round(low0), "low_after": round(best["result"]["p1_low_fps"])}
        elif real:
            # Kept as they are: say what the smoothest setup measured would have cost, so the player can judge.
            fastest = max(real, key=lambda e: e["result"]["p1_low_fps"])
            gain, lost, _ = trade(fastest["result"]["p1_low_fps"], fastest["quality"])
            out_of_reach = {"low": round(fastest["result"]["p1_low_fps"]), "low_before": round(low0),
                            "points": max(1, round(lost)) if lost > 0 else 0,
                            "smoother": gain > MIN_FALLBACK_GAIN * 100}
    if best is not None and not any(current.get(k) != v for k, v in best["changes"].items()):
        # The player's own settings are never a recommended change (#75), and nothing is said about
        # trading picture for frame rate when the answer is to keep what they have.
        best = traded = out_of_reach = None
    if keep_current or best is None:
        recommended, keep_current = None, True
    else:
        recommended = best
    return {"before": before, "recommended": recommended,
            "keep_current": keep_current, "current_quality": cur_quality,
            "max_quality": M.max_quality(vendor), "target_fps": target_fps,
            "display_target": display_target, "history": history, "mode": mode,
            "disturbed": disturbed, "traded": traded, "out_of_reach": out_of_reach,
            "learned": {"calibration": mdl.calibration, "vram_offset": mdl.vram_offset, "low_ratio": low_ratio,
                        "measured": {k: {str(i): ms for i, ms in v.items()} for k, v in mdl.measured.items()}},
            "target_reached": cur_hits or bool(best and best["hit"])}


RECHECK_EVERY = 5        # cost runs between baseline re-checks (restart-per-run path)
BATCH_SIZE = 16          # settings changes per DCS launch (no-restart path)
DRIFT_LIMIT = 0.05       # baseline moved more than this -> something else was using the PC


AT_CAP = 0.97            # a measurement this close to the test's frame-rate limit says "at least", not "exactly"
BUSY_FULL = 95.0         # graphics card load (%) that means "working flat out"
VR_LOW_RATIO = 0.8       # in a headset, plan 1% lows at no less than this share of the average
AT_CAP_HEADROOM = 1.35   # a setup that sat at the limit is assumed this much faster when the model learns from it


def _measure_costs(mdl, current, cur_rung, before, measure, measure_fast, log, measure_batch=None,
                   fps_cap=None) -> bool:
    """Full mode: measure what each setting's lowest and highest level really cost on
    this PC, one at a time against the player's own settings. Settings marked
    "measure": false cost too little to be worth measuring and keep their estimate.

    Two ways of measuring:
    - measure_batch (preferred): several changes in ONE DCS launch, restarting only the
      mission. Each batch starts and ends with the player's own settings, so a shift in
      the PC's speed during the batch is caught and the batch is thrown away.
    - one DCS launch per change, for settings DCS only applies after a restart
      ("restart": true) or when no batch function is given. The baseline is re-measured
      every few runs for the same reason.
    Discarded settings fall back to the built-in estimate. Returns True if any were."""
    base_ms = 1000.0 / before["avg_fps"]
    disturbed = False

    cap_ms = 1000.0 / (fps_cap * AT_CAP) if fps_cap else 0.0

    def commit(s, ms_at, at_limit=False):
        nonlocal disturbed
        # A run at the test's frame-rate limit hides what the setting costs (the PC was waiting,
        # not working): keep the estimate for that setting. This is not a disturbed test.
        # at_limit: a batch run itself sat at the limit. The times in ms_at are rebuilt on the first
        # run's speed, which can be off (#75), so the batch's own times decide as well.
        if at_limit or any(ms <= cap_ms for ms in ms_at.values()):
            log(f"  {s['label']}: the PC reached the test's limit of {fps_cap:.0f} FPS here, so its cost "
                "can't be measured; using the estimate")
            return
        # sanity: turning a setting DOWN cannot make DCS clearly slower
        if any(ms_at[i] > ms_at[j] * 1.03 for i in ms_at for j in ms_at if i < j):
            log(f"  {s['label']}: measurements do not make sense (lower was slower); using the estimate")
            disturbed = True
            return
        if 0 in ms_at and len(ms_at) > 1:
            for i, ms in ms_at.items():
                mdl.record_cost(s["key"], i, ms - ms_at[0])

    jobs = []                                   # (setting, level index, current index)
    for s in M.SETTINGS:
        if s.get("measure") is False:
            continue
        cur_i = M.level_index(s, current.get(s["key"], s["levels"][0]["v"]))
        for i in sorted({0, len(s["levels"]) - 1} - {cur_i}):
            jobs.append((s, i, cur_i))
    batched = [j for j in jobs if measure_batch is not None and not j[0].get("restart")]
    single = [j for j in jobs if j not in batched]

    # ---- no-restart batches ------------------------------------------------------
    deltas: dict[str, dict[int, float]] = {}    # key -> level -> ms relative to the player's settings
    at_limit: set[str] = set()                  # settings with a batch run at the test's frame-rate limit
    for n in range(0, len(batched), BATCH_SIZE):
        chunk = batched[n:n + BATCH_SIZE]
        log(f"Measuring {len(chunk)} settings changes in one DCS run: "
            + ", ".join(f"{s['label']} = {s['levels'][i]['name']}" for s, i, _ in chunk) + "...")
        try:
            res = measure_batch([None] + [{s["key"]: s["levels"][i]["v"]} for s, i, _ in chunk] + [None])
            ms = [1000.0 / r["avg_fps"] for r in res]
        except Exception as e:
            if getattr(e, "fatal", False):
                raise
            log(f"  this run failed ({e}); using built-in estimates for these settings")
            disturbed = True
            continue
        first, last = ms[0], ms[-1]
        if abs(first - last) / first > DRIFT_LIMIT:
            disturbed = True
            log("  The PC's speed changed during this run (another program was probably using it). "
                "Discarding it and using built-in estimates for these settings.")
            continue
        batch_base = (first + last) / 2
        for (s, i, _), m in zip(chunk, ms[1:-1]):
            deltas.setdefault(s["key"], {})[i] = m - batch_base
            if min(m, first, last) <= cap_ms:
                at_limit.add(s["key"])
    for s in M.SETTINGS:
        if s["key"] in deltas:
            cur_i = M.level_index(s, current.get(s["key"], s["levels"][0]["v"]))
            ms_at = {cur_i: base_ms}
            ms_at.update({i: base_ms + d for i, d in deltas[s["key"]].items()})
            commit(s, ms_at, s["key"] in at_limit)

    # ---- one DCS launch per change -------------------------------------------------
    if single:
        if measure_fast is not None:
            log("Measuring your current settings (short run)...")
            measure, base_ms = measure_fast, 1000.0 / measure_fast(None)["avg_fps"]
        pending, runs_since_check = [], 0

        def recheck():
            nonlocal base_ms, disturbed, pending, runs_since_check
            runs_since_check = 0
            if not pending:
                return
            log("Re-checking your current settings...")
            try:
                now_ms = 1000.0 / measure(None)["avg_fps"]
            except Exception as e:
                if getattr(e, "fatal", False):
                    raise
                log(f"  re-check failed ({e}); discarding the last measurements")
                now_ms = None
            if now_ms is None or abs(now_ms - base_ms) / base_ms > DRIFT_LIMIT:
                disturbed = True
                log("  The PC's speed changed during these measurements (another program was probably "
                    "using it). Discarding them and using built-in estimates for: "
                    + ", ".join(s["label"] for s, _ in pending))
                if now_ms is not None:
                    base_ms = now_ms            # carry on from the new normal
            else:
                for s, ms_at in pending:
                    commit(s, ms_at)
            pending = []

        by_setting: dict[str, tuple] = {}
        for s, i, cur_i in single:
            by_setting.setdefault(s["key"], (s, cur_i, []))[2].append(i)
        for s, cur_i, levels in by_setting.values():
            ms_at = {cur_i: base_ms}
            for i in levels:
                log(f"Measuring {s['label']} = {s['levels'][i]['name']}...")
                try:
                    r = measure({s["key"]: s["levels"][i]["v"]})
                except Exception as e:      # one failed launch must not waste the whole test
                    if getattr(e, "fatal", False):
                        raise
                    log(f"  skipped ({e}); using the built-in estimate for this level")
                    continue
                ms_at[i] = 1000.0 / r["avg_fps"]
                runs_since_check += 1
            if len(ms_at) > 1:
                pending.append((s, ms_at))
            if runs_since_check >= RECHECK_EVERY:
                recheck()
        recheck()
    # measured costs replace priors, so re-anchor the model on the baseline
    mdl.calibrate(current, cur_rung, before["avg_fps"])
    return disturbed


RUNG_KEYS = ("graphics.Upscaling", "graphics.AA", "graphics.DLSS_PerfQuality", "graphics.MSAA", "graphics.Scaling")


def describe_changes(current: dict, changes: dict, vendor: str = "nvidia", mdl=None,
                     base_ms: float | None = None) -> list[dict]:
    """Plain-language list of what would change. With a model (and the measured frame
    time of the player's settings) each row also says what it costs on this PC:
    cost_pct = share of frame time added (negative = saved), cost_basis measured|estimate."""
    labels = {s["key"]: s for s in M.SETTINGS}
    rung0 = M.current_rung(current, vendor)
    ms0 = mdl.frame_ms(current, rung0) if mdl else None

    def cost(row, config, rung, measured):
        if mdl and ms0:
            row["cost_pct"] = round((mdl.frame_ms(config, rung) - ms0) / (base_ms or ms0) * 100, 1)
            row["cost_basis"] = "measured" if measured else "estimate"
        return row

    out = []
    after = dict(current)
    after.update(changes)
    rung1 = M.current_rung(after, vendor)
    rung_changed = any(current.get(k) != changes[k] for k in RUNG_KEYS if k in changes)
    grouped = rung_changed and rung0["name"] != rung1["name"]
    if grouped:      # the three or four DCS options behind this are one choice to a player
        up = rung1["quality"] > rung0["quality"]
        out.append(cost({"key": "upscaling", "label": "Upscaling and anti-aliasing", "from": rung0["name"],
                         "to": rung1["name"], "direction": "up" if up else "down",
                         "why": "Sharper picture: more of each frame is really drawn" if up
                                else "Draws fewer pixels per frame to free up frame rate"},
                        current, rung1, False))
    for key, new in sorted(changes.items()):
        old = current.get(key)
        if old == new or (grouped and key in RUNG_KEYS):
            continue
        s = labels.get(key)
        if s:
            numeric = all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in (old, new))
            order = [lv["v"] for lv in s["levels"]]
            ascending = not numeric or order == sorted(order)
            if numeric and ascending:
                up = new > old
            else:
                up = M.level_index(s, new) > M.level_index(s, old)
            row = {"key": key, "label": s["label"], "from": M.level_name(s, old),
                   "to": M.level_name(s, new), "direction": "up" if up else "down"}
            if mdl:
                row["why"] = s.get("why", "") if up else "Lowered to free up frame rate"
                cost(row, dict(current, **{key: new}), rung0, key in mdl.measured)
            out.append(row)
        elif V.fixed_row(key, old, new):
            row = V.fixed_row(key, old, new)
            if key == "VR.pixel_density":
                cost(row, dict(current, **{key: new}), rung0, False)
            out.append(row)
        else:
            out.append({"key": key, "label": key.split(".", 1)[1], "from": old, "to": new, "direction": ""})
    if mdl:
        out.sort(key=lambda r: (r["key"] != "upscaling", -(r.get("cost_pct") or 0), r["label"]))
    return out


def measured_costs(mdl, base_ms: float) -> list[dict]:
    """What each measured setting costs at its highest measured level compared with its
    lowest, as a share of the player's frame time. Most expensive first."""
    out = []
    for s in M.SETTINGS:
        m = mdl.measured.get(s["key"])
        if not m or len(m) < 2:
            continue
        top = max(m)
        out.append({"key": s["key"], "label": s["label"], "level": s["levels"][top]["name"],
                    "lowest": s["levels"][0]["name"], "cost_pct": round(m[top] / base_ms * 100, 1)})
    return sorted(out, key=lambda r: -r["cost_pct"])
