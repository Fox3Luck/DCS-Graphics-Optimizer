# DCS Graphics Optimizer - Fox3 Managed Solutions Inc.
# Created 2026-11-10. Scorecard: rates the PC for DCS and how well the settings fit it.
"""Scorecard: how capable is this PC for DCS, and how well do the settings fit it."""
from __future__ import annotations

import json
from pathlib import Path

from . import model as M
from . import vr as V
from .sysinfo import gpu_vendor, upscaling_vendor

CALIBRATION_NAME = "dcstune-calibration.json"


def _fingerprint(info: dict, options: dict) -> dict:
    gpu = info.get("gpu") or {}
    fp = {"gpu": gpu.get("name"), "cpu": info.get("cpu"),
          "width": options.get("graphics.width"), "height": options.get("graphics.height")}
    st = V.state(info, options)
    if st:      # what was learned on the monitor says nothing about the headset, and vice versa
        fp["vr"] = [st["headset"], st["render_quality"]]
    from . import scenes
    pick = scenes.valid(info.get("bench_scene"))
    if pick:    # numbers measured over another map with another aircraft are their own set (#23)
        fp["scene"] = list(pick)
    if info.get("bench_busy") is True and scenes.busy_ok(pick):
        fp["busy"] = True       # a fourth, much heavier scene: its own set of numbers too
    if info.get("bench_cockpit") is True and scenes.cockpit_ok(pick):     # monitor or headset; "vr" above keeps them apart
        fp["cockpit"] = True    # the scene from the pilot's seat (#71): its own set of numbers as well
    return fp


RESULT_KEYS = ("graphics.Upscaling", "graphics.AA", "graphics.DLSS_PerfQuality", "graphics.MSAA",
               "graphics.Scaling", "graphics.width", "graphics.height")
MAX_RESULTS = 24


def config_key(options: dict) -> str:
    """Identifies one combination of the settings that decide frame rate, so a later
    scorecard can recognize settings that were actually measured."""
    import hashlib
    def norm(v):
        return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else v
    keys = [s["key"] for s in M.SETTINGS] + list(RESULT_KEYS)
    if options.get("VR.enable"):
        keys += ["VR.enable", "VR.pixel_density", "VR.openxr_quadView", "VR.msaaMaskSize"]
    return hashlib.sha1(json.dumps([[k, norm(options.get(k))] for k in sorted(keys)]).encode()).hexdigest()[:16]


MAX_SETS = 12     # test setups remembered: map and aircraft, cockpit, busy scene, headset or monitor (1.0.5)


def _stored_fingerprint(info: dict, options: dict) -> dict:
    """The fingerprint as it reads back from the file, so a tuple in it can never make a set miss itself."""
    return json.loads(json.dumps(_fingerprint(info, options)))


def _calibration_sets(profile: dict) -> list[dict]:
    """Every saved set of measurements, oldest first. Up to 1.0.4 the file held one set for the
    last test's setup only, so switching the test aircraft or the cockpit option fell back to the
    generic estimate until the next test (seen on an RTX 4080 at 4K: an estimated F where the
    measured numbers were well within the goal). Such a file is read as a list of one."""
    path = Path(profile["path"]) / "Config" / CALIBRATION_NAME
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return []
    if isinstance(data, dict) and isinstance(data.get("sets"), list):
        sets = data["sets"]
    elif isinstance(data, dict) and "fingerprint" in data:
        sets = [data]
    else:
        return []
    return [d for d in sets if isinstance(d, dict) and isinstance(d.get("fingerprint"), dict)]


def save_calibration(profile: dict, info: dict, options: dict, learned: dict,
                     results: list[tuple[dict, dict]] = ()) -> None:
    """Keep what a benchmark learned about this PC so later no-benchmark scorecards
    are estimated from real measurements instead of the generic hardware table.
    results: (flat options, measured summary) pairs from this test; they are kept so
    that settings which were really measured are shown with their measured numbers.
    Each test setup keeps its own set; sets for other setups are left as they are."""
    from .optionslua import atomic_write
    fp = _stored_fingerprint(info, options)
    sets = _calibration_sets(profile)
    old = next((d for d in sets if d["fingerprint"] == fp), {})
    kept = dict(old.get("results") or {})
    for opts, res in results:
        kept.pop(config_key(opts), None)       # re-insert so the newest are last
        kept[config_key(opts)] = {k: res.get(k) for k in ("p1_low_fps", "avg_fps", "vram_peak_mb")}
    data = dict(learned, fingerprint=fp, results=dict(list(kept.items())[-MAX_RESULTS:]))
    sets = [d for d in sets if d["fingerprint"] != fp] + [data]      # the newest set last
    atomic_write(Path(profile["path"]) / "Config" / CALIBRATION_NAME,
                 json.dumps({"sets": sets[-MAX_SETS:]}).encode())


def load_calibration(profile: dict, info: dict, options: dict) -> dict | None:
    """The saved measurements for this same hardware, resolution and test setup; None if there are none."""
    fp = _stored_fingerprint(info, options)
    return next((d for d in reversed(_calibration_sets(profile)) if d["fingerprint"] == fp), None)


GRADES = [(85, "A"), (70, "B"), (55, "C"), (40, "D"), (0, "F")]


def grade(score: float) -> str:
    return next(g for cut, g in GRADES if score >= cut)


def target_fps(refresh: int | None) -> int:
    """Automatic goal: hold the display's refresh rate on 1% lows, within 60-120."""
    return max(60, min(int(refresh or 60), 120))


# Goals a player can pick instead of the automatic one (beta issue #45: "my monitor is 60 Hz but
# I am fine at 30"; others want headroom above the screen's rate for busy maps and multiplayer).
GOAL_CHOICES = (30, 40, 45, 50, 60, 75, 90, 100, 120)


def chosen_goal(info: dict) -> int | None:
    """The frame-rate goal the player picked for monitor tests, or None for automatic."""
    goal = info.get("fps_goal")
    return goal if isinstance(goal, int) and not isinstance(goal, bool) and goal in GOAL_CHOICES else None


def display_goal(info: dict) -> int:
    """What a monitor test aims for at most: the player's own goal, else the screen's refresh rate."""
    return chosen_goal(info) or target_fps((info.get("gpu") or {}).get("refresh"))


def hardware_summary(info: dict, options: dict | None = None) -> list[dict]:
    """The PC at a glance, as label/value rows for the scorecard. With the player's
    options, the VR headset is listed when VR is switched on."""
    gpu = info.get("gpu") or {}
    inst = (info.get("installs") or [{}])[0]
    rows = [("Graphics card", gpu.get("name") or "unknown"),
            ("Video memory", f"{(gpu.get('vram_mb') or 0) / 1024:.0f} GB" if gpu.get("vram_mb") else "unknown"),
            ("Processor", (info.get("cpu") or "unknown")
             + (f" ({info['cores']} cores)" if info.get("cores") else "")),
            *([("Processor speed", _ghz(measured_cpu_mhz(info)) + " while DCS ran"
                + (f" (rated {_ghz(info['cpu_mhz'])})" if isinstance(info.get("cpu_mhz"), (int, float)) and info["cpu_mhz"] > 0 else ""))]
              if measured_cpu_mhz(info) else []),
            ("Memory", f"{info.get('ram_gb')} GB" if info.get("ram_gb") else "unknown"),
            ("Display", f"{gpu['width']} x {gpu['height']} at {gpu.get('refresh') or '?'} Hz" if gpu.get("width") else "unknown")]
    o = options or {}
    w, h = o.get("graphics.width"), o.get("graphics.height")
    if gpu.get("width") and w and h and (w > gpu["width"] or h > gpu["height"]):
        rows.append(("DCS picture", f"{w} x {h} (across more than one screen)"))     # #50
    st = V.state(info, options or {})
    if st:
        rows.append(("VR headset", V.describe(st)))
        soft = (st["runtime"] or "unknown") + (f", render quality {st['render_quality']:.2f}" if st["render_quality"] else "")
        rows.append(("VR software", soft))
    media = (inst.get("media") or "").upper()
    if media in ("SSD", "HDD"):
        rows.append(("DCS drive", "SSD" if media == "SSD" else "Hard disk"))
    if inst.get("version"):
        rows.append(("DCS version", inst["version"]))
    return [{"label": k, "value": v} for k, v in rows]


OVERALL_PC_WEIGHT = 0.4      # the rest is how well the settings use the PC


def overall(machine: dict, settings: dict) -> dict:
    """One headline number: 40% what the PC can do, 60% how well the settings use it."""
    score = OVERALL_PC_WEIGHT * machine["score"] + (1 - OVERALL_PC_WEIGHT) * settings["score"]
    return {"score": round(score), "grade": grade(score), "basis": settings["basis"]}


def flat_options(opts) -> dict:
    out = {}
    for section in ("graphics", "VR"):
        for k, v in opts.section(section).items():
            out[f"{section}.{k}"] = v
    return out


SPEED_MARGIN = 0.08           # measured speed this far from the table's assumption changes the rating (#67)
SPEED_LIMITS = (0.7, 1.4)     # and by no more than this


def measured_cpu_mhz(info: dict) -> int | None:
    """The processor speed measured while DCS ran in this profile's last test (#67), if it was
    measured on this same processor."""
    m = info.get("cpu_measured")
    if isinstance(m, dict) and m.get("cpu") == info.get("cpu") and isinstance(m.get("mhz"), (int, float)) \
            and 400 <= m["mhz"] <= 9000:
        return int(m["mhz"])
    return None


def _ghz(mhz) -> str:
    return f"{mhz / 1000:.1f} GHz"


def cpu_rating(info: dict) -> tuple[int, bool, str]:
    """(score, known, note) for the processor. Chips whose table entry says what speed it assumes
    are rated by the speed measured while DCS ran, when the two differ clearly (#67)."""
    name = info.get("cpu")
    c, known = M.tier_score("cpu", name)
    mhz, ref = measured_cpu_mhz(info), M.tier_speed("cpu", name)
    if mhz and ref and abs(mhz / ref - 1) >= SPEED_MARGIN:
        c = max(1, min(100, round(c * max(SPEED_LIMITS[0], min(SPEED_LIMITS[1], mhz / ref)))))
        return c, known, (f" (rated by the {_ghz(mhz)} measured while DCS ran, where this model usually "
                          f"runs at about {_ghz(ref)})")
    if mhz and not known:
        return c, known, f" (not in our table yet, estimated; it ran at {_ghz(mhz)} while DCS ran)"
    return c, known, "" if known else " (not in our table yet, estimated)"


def rate_machine(info: dict) -> dict:
    gpu = info.get("gpu") or {}
    g, g_known = M.tier_score("gpu", gpu.get("name"))
    c, c_known, c_note = cpu_rating(info)
    ram = info.get("ram_gb") or 0
    vram = (gpu.get("vram_mb") or 0) / 1024
    ram_score = 100 if ram >= 60 else 85 if ram >= 32 else 45 if ram >= 16 else 15
    vram_score = min(100, vram / 16 * 100)
    score = 0.42 * g + 0.38 * c + 0.10 * ram_score + 0.10 * vram_score
    reasons = [
        f"Graphics card: {gpu.get('name', 'unknown')} ({vram:.0f} GB) - {_word(g)}"
        + ("" if g_known else " (not in our table yet, estimated)"),
        f"Processor: {info.get('cpu', 'unknown')} - {_word(c)} speed per core, which is what limits DCS, multithreaded version included"
        + c_note,
        f"Memory: {ram} GB - " + ("plenty" if ram >= 60 else "good" if ram >= 32 else
                                  "tight for DCS; 32 GB or more avoids stutter" if ram >= 16 else "too little for DCS"),
    ]
    return {"score": round(score), "grade": grade(score), "reasons": reasons,
            "gpu_score": g, "cpu_score": c, "estimated": not (g_known and c_known)}


def _word(score: int) -> str:
    return ("top tier" if score >= 85 else "high end" if score >= 65 else "mid range"
            if score >= 45 else "entry level" if score >= 25 else "below DCS's comfortable minimum")


def rate_settings(info: dict, options: dict, machine: dict, measured: dict | None = None,
                  target: int | None = None, calibration: dict | None = None) -> dict:
    """options: flat dict from flat_options(). measured: optional benchmark summary
    {"p1_low_fps", "avg_fps", "vram_peak_mb"}."""
    gpu = info.get("gpu") or {}
    vendor = upscaling_vendor(info, options)
    width = options.get("graphics.width") or gpu.get("width") or 1920
    height = options.get("graphics.height") or gpu.get("height") or 1080
    st = V.state(info, options)
    mdl = M.Model(machine["gpu_score"], machine["cpu_score"], width, height, vendor, vr=st and st["model"])
    low_ratio, est_basis = 0.75, "estimated"   # generic: 1% lows in DCS run ~25% under typical
    if st:
        est_basis = "rough estimate for VR, not measured"
    dev = "headset" if st else "display"
    if calibration:
        mdl.calibration, mdl.vram_offset = calibration["calibration"], calibration["vram_offset"]
        mdl.measured = {k: {int(i): ms for i, ms in v.items()} for k, v in calibration.get("measured", {}).items()}
        low_ratio, est_basis = calibration["low_ratio"], "estimated from your last test"
    rung = M.current_rung(options, vendor)
    vram_total = gpu.get("vram_mb") or 0
    if not target and not st:
        # The goal a Balanced test would aim for on this PC - never choppy, and looks great - not
        # always the screen's full refresh rate. Grading every 144 Hz screen against 120 FPS called
        # good, smooth settings poor, most of all on wide multi-screen pictures (#7, #12).
        from .optimize import pick_target
        target = pick_target(mdl, display_goal(info), vram_total, low_ratio)
    target = target or (st["target"] if st else display_goal(info))

    if not measured and calibration:
        # These exact settings were benchmarked in an earlier test: show that, not a guess.
        seen = (calibration.get("results") or {}).get(config_key(options))
        if seen and seen.get("p1_low_fps"):
            measured, est_basis = seen, "measured in your last test"
    if measured:
        fps, vram_used = measured["p1_low_fps"], measured.get("vram_peak_mb")
        basis = est_basis if est_basis.startswith("measured") else "measured"
    else:
        fps, vram_used, basis = mdl.fps(options, rung) * low_ratio, mdl.vram_mb(options, rung), est_basis
    ratio = fps / target
    share = mdl.quality(options, rung) / M.max_quality(vendor)

    score, findings = 100.0, []
    if ratio < 1:
        score -= min(60, (1 - ratio) * 130)
        if ratio >= 0.9:
            findings.append(("warn", f"Frame rate dips to about {fps:.0f} FPS ({basis}), "
                                     f"just short of the {target} FPS goal for this {dev}."))
        else:
            findings.append(("bad", f"Frame rate dips to about {fps:.0f} FPS ({basis}); "
                                    f"the goal is {target}. Settings ask more than this PC can hold."))
    else:
        findings.append(("good", f"Holds about {fps:.0f} FPS in the worst moments ({basis}) "
                                 f"against a {target} FPS goal."))
    if ratio > 1.25 and share < 0.8:
        score -= (0.8 - share) * 60 * min(1.0, (ratio - 1.25) / 0.5 + 0.4)
        findings.append(("warn", f"About {min(99, (ratio - 1) * 100):.0f}% performance is going unused while image "
                                 f"quality sits at {share * 100:.0f}% of maximum. DCS could look better at no cost you would feel."))
    if vram_total and vram_used and vram_used > 0.92 * vram_total:
        score -= 15
        findings.append(("bad", f"Video memory is nearly full ({vram_used / 1024:.1f} of {vram_total / 1024:.0f} GB, "
                                f"{basis}); this causes stutter when new scenery loads."))

    untouched = set()      # findings about things this tool never changes
    for sev, penalty, text, *tag in _rules(info, options, machine, gpu, ratio, st):
        score -= penalty
        findings.append((sev, text))
        if tag and tag[0] == "untouched":      # "setup": a plain fact about the PC, not a leftover problem (#50)
            untouched.add(text)

    score = max(0, min(100, score))
    return {"score": round(score), "grade": grade(score), "basis": basis, "target_fps": target,
            "fps": round(fps, 1), "quality_share": round(share, 3),
            "vram_mb": round(vram_used) if vram_used else None,
            "aa": rung["name"], "render": _render(rung, options, st), "vr": bool(st), "findings": [{"severity": s, "text": t} | ({"untouched": True} if t in untouched else {})
                                         for s, t in findings]}


def _render(rung: dict, options: dict, st) -> dict | None:
    """What the upscaler really draws before it enlarges the picture (#65): the share of the output size
    per axis and, on a monitor, the size in pixels. None when the picture is drawn at full size or more."""
    scale = rung.get("render_scale") or 1.0
    if scale >= 0.99:
        return None
    w, h = options.get("graphics.width"), options.get("graphics.height")
    out = {"scale": round(scale, 3)}
    if not st and isinstance(w, (int, float)) and isinstance(h, (int, float)) and w > 0 and h > 0:
        out.update(w=int(round(w * scale)), h=int(round(h * scale)), out_w=int(w), out_h=int(h))
    return out


def _rules(info, o, machine, gpu, ratio, st=None):
    g = lambda k, d=None: o.get("graphics." + k, d)
    vram_gb = (gpu.get("vram_mb") or 0) / 1024
    ram = info.get("ram_gb") or 0
    if st:
        yield from V.rules(st, o, machine, ratio)
    dw, dh = gpu.get("width"), gpu.get("height")
    if not st and dw and dh and g("width") and (g("width") > dw or g("height") > dh):
        setup = g("multiMonitorSetup")
        screens = ((info.get("display") or {}).get("count") or 1) > 1
        if (setup and setup != "1camera") or screens:
            # A picture bigger than the main screen on purpose: exported MFDs or several monitors
            # (beta issue #7). It is not a mistake, and the tool never changes it.
            # Worded as information, not as a warning (#50: a triple-monitor player read the old text
            # as "something is wrong").
            yield "info", 0, (f"Your DCS picture is {g('width')} x {g('height')}, spread across more than one screen"
                              + (f" (DCS monitor setup \"{setup}\")" if setup and setup != "1camera" else "")
                              + ". The test measures at that full size, and your resolution and monitor setup "
                              "are kept exactly as they are."), "setup"
        else:
            yield "warn", 6, (f"DCS is set to {g('width')}x{g('height')} but the desktop is {dw}x{dh}. "
                              "The extra pixels are rendered and then thrown away or pushed off-screen."), "untouched"
    if vram_gb >= 12 and g("textures") is not None and g("textures") < 2:
        yield "warn", 5, f"Textures are not on High although the card has {vram_gb:.0f} GB of video memory to hold them."
    if vram_gb >= 12 and g("terrainTextures") == "min":
        yield "warn", 4, f"Terrain textures are on Low; a {vram_gb:.0f} GB card shows the High set with no frame-rate cost."
    if vram_gb and vram_gb < 8 and g("textures") == 2:
        yield "bad", 8, f"High textures on a {vram_gb:.0f} GB card overflow video memory in most modules."
    if ram and ram < 32 and (g("preloadRadius") or 0) > 60000:
        yield "warn", 5, f"Preload radius is {g('preloadRadius')} with {ram} GB of memory; this can push Windows into swapping.", "untouched"
    if ram >= 48 and (g("preloadRadius") or 0) < 60000:
        yield "info", 2, "Preload radius is low for a PC with this much memory; raising it reduces pop-in stutter.", "untouched"
    if not st and g("Upscaling") == "DLSS" and (g("DLSS_PerfQuality") or 0) >= 3 and (g("height") or 0) <= 1440:
        yield "warn", 5, "DLSS Performance at this resolution makes cockpit text and distant aircraft blurry."
    if g("Upscaling") in ("DLSS", "FSR", "NIS") and ratio > 1.4:
        yield "info", 3, "Upscaling is on although the PC has room to render at full resolution, which is sharper."
    if g("AA") == "MSAA" and g("MSAA") == 2 and machine["gpu_score"] < 60 and g("Upscaling", "OFF") == "OFF":
        yield "warn", 4, "MSAA 4x is the most expensive anti-aliasing mode in DCS for this class of card."
    if g("AA", "OFF") == "OFF" and g("Upscaling", "OFF") == "OFF":
        yield "warn", 4, "Anti-aliasing is off; edges and distant aircraft shimmer."
    if g("anisotropy") is not None and g("anisotropy") < 3 and machine["gpu_score"] >= 30:
        yield "info", 2, "Anisotropic filtering is low; 16x sharpens runways and ground textures almost for free."
    if machine["gpu_score"] < 45:
        heavy = [n for n in ("SSAO", "SSLR", "SSS") if g(n)]
        if heavy:
            yield "warn", 4, f"{', '.join(heavy)} cost a lot on this graphics card for a small visual gain."
    for inst in info.get("installs", []):
        if (inst.get("media") or "").upper() == "HDD":
            yield "warn", 4, "DCS is installed on a hard disk; an SSD removes most loading stutter."
            break
