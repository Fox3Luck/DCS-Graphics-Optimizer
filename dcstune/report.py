# DCS Graphics Optimizer - Fox3 Managed Solutions Inc.
# Created 2026-11-10. Turns a test report into the page shown in the window and saved for the player.
"""Turns a test report (the dict Engine.optimize saves) into HTML: a fragment shown in
the window and a self-contained page saved beside the screenshots for the player to
keep or share. One renderer, so the window and the saved report always agree."""
from __future__ import annotations

from html import escape as e

from .community import LINKS

SCENE_LABELS = {"city": "City pass", "airfield": "Airfield ramp", "clouds": "Cloud layer", "busy": "Busy airfield",
                "cockpit": "City pass, from the cockpit"}

# Shared by the window and the saved page. A and B must not look the same.
CSS = """
:root { --bg:#10151c; --panel:#18202b; --line:#273342; --text:#e6edf5; --dim:#8fa1b5;
        --accent:#4cc2ff; --good:#4fd18b; --ok:#b9d64e; --warn:#f2b94b; --bad:#ff6b6b; }
@media (prefers-color-scheme: light) {
  :root { --bg:#f3f5f8; --panel:#fff; --line:#d9e0e8; --text:#17212c; --dim:#5b6b7c;
          --accent:#0b78c2; --good:#1c8f55; --ok:#6f8f12; --warn:#a86a00; --bad:#c43030; } }
.letter { width:56px; height:56px; border-radius:12px; display:inline-grid; place-items:center;
          font-size:30px; font-weight:700; color:#0c1117; }
.letter.sm { width:30px; height:30px; font-size:17px; border-radius:7px; vertical-align:middle; margin-right:8px; }
.A { background:var(--good); } .B { background:var(--ok); } .C { background:var(--warn); } .D,.F { background:var(--bad); }
.rep table { width:100%; border-collapse:collapse; }
.rep td, .rep th { text-align:left; padding:7px 8px; border-bottom:1px solid var(--line); vertical-align:top; }
.rep th { color:var(--dim); font-weight:600; font-size:13px; }
.rep tr:last-child td { border-bottom:0; }
.rep .up { color:var(--good); font-weight:600; } .rep .down { color:var(--warn); font-weight:600; }
.rep .dim { color:var(--dim); } .rep .big { font-size:22px; font-weight:700; margin:0 0 6px; }
.rep .meta { color:var(--dim); margin:0 0 4px; }
.rep h3 { font-size:15px; margin:22px 0 8px; color:var(--dim); font-weight:600; }
.rep .note { border-left:3px solid var(--accent); padding:8px 12px; margin:10px 0; background:var(--bg); border-radius:0 8px 8px 0; }
.rep .note.err { border-color:var(--bad); }
.rep .scroll { overflow-x:auto; }
.rep .shots { display:grid; grid-template-columns:1fr 1fr; gap:10px; margin-bottom:12px; }
.rep .shots.three { grid-template-columns:1fr 1fr 1fr; }
.rep .shots figure { margin:0; } .rep .shots img { width:100%; border-radius:8px; display:block; border:1px solid var(--line); }
.rep .shots figcaption { font-size:13px; color:var(--dim); padding-top:4px; }
.rep ul { margin:0; padding-left:18px; } .rep li { padding:3px 0; }
@media (max-width:560px) { .rep .shots, .rep .shots.three { grid-template-columns:1fr; } }
"""


def gb(mb) -> str:
    return f"{mb / 1024:.1f} GB" if mb else "not measured"


def cost_text(row: dict, base_fps: float | None = None) -> str:
    """What one change costs. With the average frame rate of the player's own settings, a
    measured cost is also said in frames per second, since a percentage can be read two ways
    (#24). Estimates stay a percentage: turned into FPS, a rough estimate of a big saving
    becomes a wildly wrong number (a real run: estimate +261 FPS, measured +65)."""
    pct = row.get("cost_pct")
    if pct is None:
        return ""
    basis = "measured" if row.get("cost_basis") == "measured" else "estimate"
    if abs(pct) < 0.5:
        return f"Almost nothing ({basis})"
    word = "of frame rate" if pct > 0 else "frame rate gained"
    share = f"{abs(pct):.0f}%" if abs(pct) >= 10 else f"{abs(pct):.1f}%"
    fps = ""
    if base_fps and basis == "measured" and pct > -100:
        diff = round(base_fps / (1 + pct / 100) - base_fps)
        if diff:
            fps = f", {'+' if diff > 0 else '-'}{abs(diff)} FPS"
    return f"About {share} {word}{fps} ({basis})"


def _grade(card: dict | None) -> str:
    if not card:
        return ""
    return f'<span class="letter sm {e(card["grade"])}">{e(card["grade"])}</span>{card["score"]} / 100'


def _fps(v) -> str:
    return f"{v:.0f} FPS" if v else "not measured"


def _meta(rep: dict) -> str:
    bits = []
    if rep.get("kind"):
        bits.append(rep["kind"])
    if rep.get("scene"):                    # the player's own map and aircraft (#23)
        bits.append("flown with " + str(rep.get("scene_label")))
    if rep.get("busy"):                     # the fourth scene (#23, #35)
        bits.append("with the busy airfield scene")
    if rep.get("cockpit"):                  # the scene from the pilot's seat (#71)
        bits.append("with the cockpit scene")
    if rep.get("created"):
        bits.append(rep["created"])
    if rep.get("duration_min"):
        bits.append(f'{rep["duration_min"]} minutes')
    if rep.get("runs"):
        bits.append(f'DCS started {rep["runs"]} times')
    return " &middot; ".join(e(str(b)) for b in bits)


# Graphics card load (%) while a scene was timed, from Windows' counter. On the test PC (RTX 4080,
# Ryzen 9800X3D) 4K DLAA read 93-96% and everything turned down 89-90%.
GPU_BOUND, CPU_BOUND = 92, 75


AT_CAP = 0.97      # as optimize.AT_CAP: this close to the test's frame limit means "at least", not "exactly"


def _capped(sc: dict, cap) -> bool:
    """Did this scene run at the test's frame limit? Then the graphics card was waiting for the
    limit, not working flat out, and its busy figure says nothing about the hardware (#66)."""
    return bool(cap) and (sc.get("avg_fps") or 0) >= cap * AT_CAP


def _limit(busy, capped: bool = False) -> str:
    if capped:
        return "the test's frame limit"
    if busy is None:
        return ""
    if busy >= GPU_BOUND:
        return "graphics card"
    if busy <= CPU_BOUND:
        return "processor"
    return "both about equally"


def _limits(res: dict, cap=None) -> list[str]:
    """What held the frame rate back in each scene of the player's own settings (#31). The test
    switches vertical sync off and limits the frame rate to twice the goal, so below that limit
    a graphics card that is not kept busy is waiting for the processor (DCS's simulation and the
    work of preparing each frame). A scene that ran at the limit is held back by the limit (#66)."""
    scenes = [sc for sc in res.get("scenes") or [] if sc.get("gpu_busy") is not None or _capped(sc, cap)]
    if not scenes:
        return []
    h = ['<h3>What limits your frame rate</h3><div class="scroll"><table><tr><th>Scene</th>'
         '<th>Graphics card busy</th><th>Held back by</th></tr>']
    for sc in scenes:
        busy = f'{sc["gpu_busy"]}%' if sc.get("gpu_busy") is not None else ""
        h.append(f'<tr><td>{e(SCENE_LABELS.get(sc.get("name"), str(sc.get("name"))))}</td>'
                 f'<td>{busy}</td><td>{e(_limit(sc.get("gpu_busy"), _capped(sc, cap)))}</td></tr>')
    h.append("</table></div>")
    worst = min(scenes, key=lambda sc: sc.get("p1_low_fps") or 1e9)
    which = _limit(worst.get("gpu_busy"), _capped(worst, cap))
    where = e(SCENE_LABELS.get(worst.get("name"), str(worst.get("name"))).lower())
    if which == "the test's frame limit":
        h.append(f'<p class="meta">Even the slowest scene ({where}) ran at the test\'s limit of {cap:.0f} FPS, so '
                 'neither the graphics card nor the processor was working flat out. Your PC has room to spare '
                 'at these settings.</p>')
    elif which == "graphics card":
        h.append(f'<p class="meta">In the slowest scene ({where}) your graphics card is working flat out. Graphics '
                 'settings such as resolution and upscaling, shadows and clouds are what move your frame rate; a '
                 'faster processor would not help much.</p>')
    elif which == "processor":
        h.append(f'<p class="meta">In the slowest scene ({where}) the graphics card is mostly waiting for the processor. '
                 'Lowering picture quality will not help much there; settings that add things to draw (visibility '
                 'range, civilian traffic, trees and scenery detail) ease it. Busy multiplayer servers and detailed '
                 'aircraft add more processor work, so expect lower frame rates there than in this test.</p>')
    elif which:
        h.append(f'<p class="meta">In the slowest scene ({where}) the graphics card and the processor are both near '
                 'their limit, so lowering either kind of setting helps a little.</p>')
    return h


def out_of_reach_note(rep: dict, has: bool) -> list[str]:
    """What the report says when no setup measured holds the goal (#70): what was traded for the frames
    gained, or why the player's settings were kept."""
    if rep.get("target_reached") is not False:
        return []
    goal, mode = rep.get("target_fps"), e(str(rep.get("mode_label") or "Balanced"))
    tr, kept = rep.get("traded"), rep.get("out_of_reach")
    if has and tr:
        price = (f'{tr["points"]} point{"s" if tr["points"] != 1 else ""} of image quality (out of 100)'
                 if tr["points"] else "no image quality")
        kind = ("the smoothest result measured" if rep.get("mode") == "smooth"
                else f"the best trade measured for the {mode} choice")
        return [f'<p class="note">This PC cannot hold {goal} FPS in the heaviest scene. This is {kind}: the worst '
                f'moments go from {tr["low_before"]} to {tr["low_after"]} FPS, and it gives up {price} for that.</p>']
    if has:
        return [f'<p class="note">This PC cannot hold {goal} FPS in the heaviest scene; '
                'this is the smoothest result measured.</p>']
    if kept and (rep.get("mode") == "smooth" or not kept.get("smoother", True) or not kept["points"]):
        return [f'<p class="note">This PC cannot hold {goal} FPS in the heaviest scene, and no setup measured was '
                f'noticeably smoother than yours (best: {kept["low"]} FPS in the worst moments, yours: '
                f'{kept["low_before"]}), so your settings are kept. Pick a lower frame rate to aim for.</p>']
    if kept:
        return [f'<p class="note">This PC cannot hold {goal} FPS in the heaviest scene. The smoothest setup measured '
                f'reached {kept["low"]} FPS in the worst moments (yours: {kept["low_before"]}) and would give up '
                f'{kept["points"]} points of image quality (out of 100) for it. That is too much picture for too few '
                f'frames for the {mode} choice, so your settings are kept. Choose Smoothness to get the fastest setup '
                'anyway, or pick a lower frame rate to aim for.</p>']
    return []


def vsync_note(rep: dict) -> str:
    """The player flies with V-Sync on, and every test run switches it off so runs can be compared
    (#74). Say so: the numbers were measured without it, the tool does not change it, and what it
    does to the frame rate in the air. A report from before 1.0.3 has no "vsync" and gets no note."""
    vs = rep.get("vsync")
    if not vs:
        return ""
    hz = vs.get("refresh")
    after = rep.get("after_result") if rep.get("after") and rep.get("changes") else None
    low = ((after or rep.get("before_result") or {}).get("p1_low_fps")) or 0
    text = ('V-Sync is switched on in your DCS settings. The test switches it off while it measures, so that '
            'every run can be compared, and puts it back afterwards: the frame rates below were measured '
            'without it, and the tool does not change your V-Sync setting. ')
    if hz:
        text += (f'With V-Sync on, DCS shows no more frames than your {hz:.0f} Hz monitor can display, and when '
                 f'the PC can&rsquo;t hold {hz:.0f} FPS the frame rate can fall in steps instead of smoothly. ')
        if low and low < hz:
            text += (f'The worst moments here ({low:.0f} FPS) are below {hz:.0f} FPS, so that can happen on this PC '
                     'and can feel like stutter. ')
        elif low:      # measured, and at or above the monitor's rate; with no measured 1% low, neither is said
            text += f'The worst moments here stayed at or above {hz:.0f} FPS, so it should rarely happen. '
    else:
        text += ('With V-Sync on, DCS shows no more than your monitor&rsquo;s refresh rate, and when the PC '
                 'can&rsquo;t hold it the frame rate can fall in steps instead of smoothly. ')
    text += ('If DCS stutters in the air although these numbers look good, V-Sync (DCS Options, System) is '
             'worth a try both ways.')
    return f'<p class="note">{text}</p>'


def remeasured_note(rep: dict) -> str:
    """The first measurement of the player's settings came out too slow and was repeated (#75)."""
    r = rep.get("remeasured")
    if not r:
        return ""
    return (f'<p class="note">Your current settings were measured twice. The first run showed {r["avg_first"]} FPS '
            f'({r["low_first"]} in the worst moments), but a later run showed they are clearly faster than that, so '
            f'your settings were measured again: {r["avg"]} FPS ({r["low"]} in the worst moments). Something else '
            'was probably using the PC during the first run. This report uses the second measurement. '
            'For the most accurate result, close other programs before a test.</p>')


def stutter_section(rep: dict) -> list[str]:
    """Stutter causes outside the graphics settings that the tool found but never changes (#64)."""
    found = rep.get("stutter") or []
    if not found:
        return []
    h = ['<h3>Stutter checks</h3><p class="sub">Things outside the graphics settings that can cause stutter. '
         'The tool only looked; it changed none of them. Each one is yours to decide.</p><ul>']
    for f in found:
        h.append(f'<li><b>{e(str(f.get("title") or ""))}.</b> {e(str(f.get("text") or ""))} '
                 f'<i>If you want to change it:</i> {e(str(f.get("fix") or ""))}</li>')
    h.append("</ul>")
    return h


SOFT_SCALE = 0.62        # DLSS Balanced and below, FSR below about 60%: softness you can see


def render_text(card: dict) -> str:
    """' (drawn at 1280 x 720, shown at 2560 x 1440)' after the upscaler's name (#65)."""
    r = card.get("render")
    if not r:
        return ""
    if r.get("w"):
        return (f'<br><span class="sub">drawn at {int(r["w"])} x {int(r["h"])}, '
                f'shown at {int(r["out_w"])} x {int(r["out_h"])}</span>')
    return f'<br><span class="sub">drawn at {float(r["scale"]) * 100:.0f}% of the picture size, then enlarged</span>'


def sharpness_note(before: dict, after: dict | None) -> str:
    """The recommendation gets its frame rate from drawing a smaller picture than the player has now, small
    enough to see (#65): say that it trades sharpness for detail, and how to keep the sharp picture."""
    if not after:
        return ""
    new, old = (after.get("render") or {}).get("scale"), (before.get("render") or {}).get("scale") or 1.0
    if not new or new > SOFT_SCALE or new >= old - 0.01:
        return ""
    return ('<p class="note">This recommendation trades sharpness for detail. Much of its frame rate comes from '
            f'{e(str(after.get("aa") or "the upscaler"))} drawing a smaller picture and enlarging it, and that room '
            'is spent on higher detail settings. Distant aircraft, cockpit text and fine lines can look softer than '
            f'with {e(str(before.get("aa") or "your current choice"))}. If you prefer the sharper picture, keep '
            'your current settings. You can also leave "Upscaling and anti-aliasing" unticked when you apply the '
            'changes, but the higher detail settings then cost frame rate that the frame rates in this report do not show.</p>')


def _compared(rep: dict, img) -> list[str]:
    """The optional side-by-side of DLAA, DLSS Quality and DLSS Balanced: numbers first, then a
    screenshot of the same moment for each."""
    rows = rep.get("compared") or []
    if not rows:
        return []
    cap = rep.get("fps_cap")
    h = ['<h3>DLAA and DLSS side by side</h3><p class="meta">Only this choice was changed; all your other settings, '
         'including sharpness, stayed as they are. Which picture looks better is up to you: open the screenshots '
         'at full size and look at cockpit text, distant aircraft and fine lines.</p>'
         '<div class="scroll"><table><tr><th>Choice</th><th>Worst moments (1% low)</th><th>Average frame rate</th></tr>']
    limited = False
    for r in rows:
        name = e(r["name"]) + (" (yours now)" if r.get("yours") else "") + render_text(r)
        if r.get("avg_fps") is None:
            h.append(f'<tr><td>{name}</td><td colspan="2" class="dim">Not measured</td></tr>')
            continue
        at = _capped(r, cap)
        limited = limited or at
        h.append(f'<tr><td>{name}</td><td>{_fps(r.get("p1_low_fps"))}</td>'
                 f'<td>{"at least " if at else ""}{_fps(r["avg_fps"])}</td></tr>')
    h.append("</table></div>")
    if limited:
        h.append(f'<p class="meta">&ldquo;At least&rdquo;: that run reached the test&rsquo;s limit of {cap:.0f} FPS, '
                 'so it could go faster without the limit. When two choices both reach it, small differences between '
                 'them, also in the worst moments, are chance and don&rsquo;t say which one is faster.</p>')
    scenes = list(dict.fromkeys(n for r in rows for n in (r.get("shots") or {})))
    for scene in scenes:
        label = SCENE_LABELS.get(scene, str(scene))
        figs = [f'<figure><a href="{e(img(f))}" target="_blank"><img loading="lazy" src="{e(img(f))}" '
                f'alt="{e(label)}, {e(r["name"])}"></a><figcaption>{e(label)} &ndash; {e(r["name"])}</figcaption></figure>'
                for r in rows if (f := (r.get("shots") or {}).get(scene))]
        if figs:
            h.append(f'<div class="shots{" three" if len(figs) > 2 else ""}">{"".join(figs)}</div>')
    return h


def cap_note(rep: dict) -> str:
    """When the player's own settings ran at the test's frame limit in most scenes, say what that
    means for the rest of the report (#66): the per-setting costs could not be timed (a setting
    that changes nothing below the limit measures as free) and the busy figures show the limit."""
    cap = rep.get("fps_cap")
    scenes = (rep.get("before_result") or {}).get("scenes") or []
    at = [sc for sc in scenes if _capped(sc, cap)]
    if not cap or not scenes or len(at) * 2 < len(scenes):
        return ""
    where = "the headset's refresh rate" if rep.get("vr") else "the test's frame limit"
    many = "every scene" if len(at) == len(scenes) else f"{len(at)} of the {len(scenes)} scenes"
    est = any(c.get("cost_basis") == "estimate" for c in rep.get("change_list") or [])
    return (f'<p class="note">Your current settings ran at {where} ({cap:.0f} FPS) in {many}. That is good news: '
            'this PC has room to spare. It also means '
            + ('the costs in the table below are estimates, because a change can\'t be timed when the frame rate '
               'is already at the limit, and ' if est else '')
            + 'the graphics card busy figures reflect the limit, not what your hardware can do.</p>')


def fragment(rep: dict, img=lambda name: name, pick: bool = False) -> str:
    """The test result. img(name) -> URL for a screenshot file of this report.
    pick: the window adds a tick box to each change so the player can leave some out (#24)."""
    window = pick
    before, after = rep.get("before") or {}, rep.get("after")
    br, ar = rep.get("before_result") or {}, rep.get("after_result") or {}
    has = bool(after and rep.get("changes"))
    ob, oa = rep.get("overall_before"), rep.get("overall_after")
    h = ['<div class="rep">']
    if has and ob and oa:
        h.append(f'<p class="big">Overall {e(ob["grade"])} ({ob["score"]}) &rarr; {e(oa["grade"])} ({oa["score"]})</p>')
    elif has:
        h.append(f'<p class="big">Grade {e(before.get("grade", "?"))} &rarr; {e(after["grade"])}</p>')
    else:
        h.append('<p class="big">Your settings are already the best match.</p>')
    if _meta(rep):
        h.append(f'<p class="meta">{_meta(rep)}</p>')
    if rep.get("target_fps"):
        h.append(f'<p class="meta">Goal: hold {rep["target_fps"]} FPS in the worst moments'
                 + (f' ({e(rep["mode_label"])})' if rep.get("mode_label") else '')
                 + (f', from your own goal of {int(rep["goal_chosen"])} FPS' if rep.get("goal_chosen") else '') + '.</p>')
    if rep.get("applied"):
        h.append(f'<p class="note">These settings were applied on {e(str(rep["applied"]))}. '
                 'Use Undo in the app to go back.</p>')
    if rep.get("vr_skipped"):
        h.append('<p class="note">VR is switched on in this DCS profile. This test ran on the monitor, so the '
                 'numbers below are monitor numbers, and no VR setting is changed. DCS uses the same graphics '
                 'settings in the headset, so applying these can make VR slower; the tool asks before it does.</p>')
    if rep.get("vr"):
        h.append('<p class="note">Measured in the VR headset. The headset test is new and still being tried on '
                 'different headsets: please tell us how it went, as text, in the Discord channel or on GitHub '
                 '(your headset, graphics card, these numbers, and how it felt in the air).</p>')
    if rep.get("disturbed"):
        h.append('<p class="note err">Another program was using the PC during part of this test, so some '
                 'measurements were discarded. For the most accurate result, close other programs and run it again.</p>')
    if rep.get("pimax_home_closed"):
        h.append('<p class="note">Pimax Home (Pimax&rsquo;s 3D lobby) was closed for this test, as you asked. '
                 'Pimax Play starts it again later; switch it off in Pimax Play&rsquo;s settings if you don&rsquo;t use it.</p>')
    if rep.get("cockpit_left_out"):
        h.append('<p class="note">The cockpit scene was left out: it could not be flown with this test aircraft. The other '
                 'scenes were measured as usual, and the cockpit scene is now switched off. To use it, pick another '
                 'aircraft, such as the F/A-18C, and switch it on again.</p>')
    if rep.get("vram_headset_mb"):
        h.append(f'<p class="note err">Your headset software was holding {rep["vram_headset_mb"] / 1024:.1f} GB of video memory '
                 'before DCS started (usually its home screen). DCS ran short of memory, so these numbers are too low. '
                 'Switch the home screen off in the headset software and test again.</p>')
    if rep.get("optiscaler"):
        if rep.get("optiscaler_dlss"):
            h.append('<p class="note">OptiScaler is installed in your DCS folder. DLSS and DLAA below mean '
                     'DCS&rsquo;s DLSS setting, which OptiScaler turns into FSR or XeSS on this card; the frame '
                     'rates were measured with it running.</p>')
        elif rep.get("optiscaler_nvidia"):
            h.append('<p class="note">OptiScaler is installed in your DCS folder, and the frame rates were '
                     'measured with it running.</p>')
        else:
            h.append('<p class="note">OptiScaler is installed in your DCS folder, and the frame rates were '
                     'measured with it running. The tool chooses between the upscalers DCS itself offers on '
                     'this card; select DLSS or DLAA in DCS first if you want the test to use the OptiScaler path.</p>')
    if rep.get("vram_other_mb"):
        h.append(f'<p class="note err">Other programs were using {rep["vram_other_mb"] / 1024:.1f} GB of video memory '
                 'before DCS started. The video memory figures below include them, and the recommendation may be '
                 'more cautious than needed. For the most accurate result, close them and run the test again.</p>')
    h.extend(n for n in (remeasured_note(rep), cap_note(rep), vsync_note(rep)) if n)
    h.extend(out_of_reach_note(rep, has))
    if has and (note := sharpness_note(before, after)):
        h.append(note)

    cols = [("Before" if has else "Your settings", before, br, ob)] + ([("Recommended", after, ar, oa)] if has else [])
    rows = [
        ("Settings grade", lambda c, r, o: _grade(c)),
        ("Overall score", lambda c, r, o: _grade(o)),
        ("Worst moments (1% low)", lambda c, r, o: _fps(r.get("p1_low_fps"))),
        ("Average frame rate", lambda c, r, o: _fps(r.get("avg_fps"))),
        ("Video memory at peak", lambda c, r, o: gb(r.get("vram_peak_mb"))),
        ("Image quality", lambda c, r, o: f'{c["quality_share"] * 100:.0f}% of maximum' if c.get("quality_share") is not None else ""),
        ("Upscaling and anti-aliasing", lambda c, r, o: e(str(c.get("aa") or "")) + render_text(c)),
    ]
    h.append('<h3>Measured in DCS</h3><div class="scroll"><table><tr><th></th>'
             + "".join(f"<th>{name}</th>" for name, *_ in cols) + "</tr>")
    for label, fn in rows:
        cells = [fn(c, r, o) for _, c, r, o in cols]
        if any(cells):
            h.append(f"<tr><td>{label}</td>" + "".join(f"<td>{c}</td>" for c in cells) + "</tr>")
    h.append("</table></div>")
    h.extend(_limits(br, rep.get("fps_cap")))

    changes = rep.get("change_list") or []
    if has and changes:
        extra = any("cost_pct" in c or c.get("why") for c in changes)
        pick = pick and not rep.get("applied") and len(changes) > 1
        skipped = set(rep.get("skipped") or ())
        base_fps = br.get("avg_fps")
        h.append('<h3>What changes, and what it costs on this PC</h3>')
        if pick:
            h.append('<p class="meta">Untick anything you would rather keep as it is, then press Apply. '
                     'The costs are on your average frame rate of ' + _fps(base_fps) + '.</p>')
        elif base_fps and extra:
            h.append(f'<p class="meta">The costs are on your average frame rate of {_fps(base_fps)}.</p>')
        only = len(changes) == 1 and base_fps and ar.get("avg_fps")
        h.append('<div class="scroll"><table><tr>' + ("<th>Apply</th>" if pick else "") + '<th>Setting</th>'
                 "<th>Now</th><th>Recommended</th>" + ("<th>What you get</th><th>Cost on this PC</th>" if extra else "") + "</tr>")
        for c in changes:
            box = (f'<td><input type="checkbox" class="pick" data-key="{e(str(c.get("key") or ""))}" '
                   f'aria-label="Apply {e(str(c["label"]))}" checked></td>') if pick else ""
            # A single change was measured on its own: say what DCS really did.
            cost = (f'Measured: {base_fps:.0f} to {ar["avg_fps"]:.0f} FPS average' if only
                    else cost_text(c, base_fps))
            kept = c.get("key") in skipped
            row_cls = ' class="dim"' if kept else ""
            h.append(f'<tr{row_cls}>{box}<td>{e(str(c["label"]))}'
                     + (" (not applied, kept as it was)" if kept else "") + f'</td><td>{e(str(c["from"]))}</td>'
                     f'<td class="{e(c.get("direction") or "")}">{e(str(c["to"]))}</td>'
                     + (f'<td>{e(c.get("why") or "")}</td><td class="dim">{e(cost)}</td>' if extra else "") + "</tr>")
        h.append("</table></div>")

    h.extend(_hud(rep, window))

    left = [f for f in (after if has else before).get("findings", []) if f.get("severity") != "good"]
    if left:
        h.append("<h3>Still worth knowing</h3><ul>")
        for f in left:
            pre = "This tool does not change this, so it is still true: " if f.get("untouched") else ""
            h.append(f"<li>{e(pre + f['text'])}</li>")
        h.append("</ul>")

    h.extend(stutter_section(rep))

    costs = rep.get("costs") or []
    if costs:
        h.append('<h3>What each setting costs on this PC (measured)</h3><div class="scroll"><table>'
                 "<tr><th>Setting</th><th>Compared</th><th>Frame rate it costs</th></tr>")
        for c in costs:
            pct = c["cost_pct"]
            txt = "Almost nothing" if abs(pct) < 0.5 else f"About {pct:.1f}%"
            h.append(f'<tr><td>{e(c["label"])}</td><td>{e(c["level"])} instead of {e(c["lowest"])}</td><td>{txt}</td></tr>')
        h.append("</table></div>")

    h.extend(_compared(rep, img))

    shots = rep.get("shots") or []
    if shots:
        h.append("<h3>The same moment, before and recommended</h3>" if has else "<h3>Screenshots from the test</h3>")
        for s in shots:
            name = SCENE_LABELS.get(s.get("scene"), str(s.get("scene")))
            figs = [f'<figure><a href="{e(img(s[k]))}" target="_blank"><img loading="lazy" src="{e(img(s[k]))}" '
                    f'alt="{e(name)} {cap.lower()}"></a><figcaption>{e(name)} &ndash; {cap}</figcaption></figure>'
                    for k, cap in (("before", "Before" if has else "Your settings"), ("after", "Recommended")) if s.get(k)]
            h.append(f'<div class="shots">{"".join(figs)}</div>')
    h.append("</div>")
    return "".join(h)


def _hud(rep: dict, window: bool) -> list[str]:
    """The optional HUD and MFD line (#68): offered with DLSS, DLAA or FSR, as its own checkbox in
    the window, off until the player checks it."""
    if rep.get("hud_applied"):
        return ['<h3>Sharper HUD and cockpit displays</h3><p class="meta">On: DCS draws the HUD and MFDs after '
                'upscaling (one line in Config\\autoexec.cfg). Undo in the app takes it out again.</p>']
    if not rep.get("hud_tip"):
        return []
    h = ['<h3>Sharper HUD and cockpit displays (optional)</h3>']
    if window:
        h.append('<p><label><input type="checkbox" class="hud"> Draw the HUD and MFDs after upscaling</label></p>')
    h.append('<p class="meta">With DLSS, DLAA or FSR, DCS can soften the HUD and the cockpit displays along with the '
             'rest of the picture, and small symbols can shimmer. One line in DCS&rsquo;s Config\\autoexec.cfg has '
             'DCS draw them after upscaling, so they stay sharp. It doesn&rsquo;t change your frame rate noticeably. '
             + ('It stays off unless you check the box; anything else in that file is left as it is, and Undo takes '
                'the line out again.' if window else 'You can turn it on in the app.') + '</p>')
    return h


def _footer(rep: dict) -> str:
    """Where the numbers come from: the scenes really flown (#50: it used to say Caucasus every time)."""
    where = (e(str(rep.get("scene_label"))) if rep.get("scene") and rep.get("scene_label")
             else "the free Su-25T over the Caucasus map")
    busy = " and a busy airfield" if rep.get("busy") else ""
    seat = "the same city pass from the pilot's seat, " if rep.get("cockpit") else ""
    return (f"Frame rates were measured on this PC in fixed scenes flown with {where} ({seat}a city pass, an airfield "
            f"ramp, a cloud layer{busy}).")


MULTIPLAYER = (f'PC tuned, but multiplayer still stutters? Check your mission with <a href="{LINKS["missionrx"]}" '
               f'target="_blank" rel="noopener">MissionRX</a>, or run it on a <a href="{LINKS["servers"]}" '
               f'target="_blank" rel="noopener">Fox3 dedicated server</a>.')


def page(rep: dict) -> str:
    """Self-contained report page; screenshots are files in the same folder."""
    hw = "".join(f"<tr><td class='dim'>{e(str(r['label']))}</td><td>{e(str(r['value']))}</td></tr>"
                 for r in rep.get("hardware") or [])
    m = rep.get("machine") or {}
    pc = (f"<h3>This PC for DCS: {_grade(m)}</h3><div class='scroll'><table>{hw}</table></div>") if hw and m else ""
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>DCS Graphics Optimizer report</title>
<style>{CSS}
* {{ box-sizing:border-box; }}
body {{ margin:0; background:var(--bg); color:var(--text); font:15px/1.5 "Segoe UI",system-ui,sans-serif; }}
main {{ max-width:920px; margin:0 auto; padding:24px 16px 40px; }}
h1 {{ font-size:22px; margin:0 0 14px; }}
.card {{ background:var(--panel); border:1px solid var(--line); border-radius:10px; padding:18px; }}
.more {{ margin:14px 0 0; }} .more a, footer a {{ color:var(--accent); }}
footer {{ color:var(--dim); font-size:13px; margin-top:16px; }}
</style></head><body><main>
<h1>DCS Graphics Optimizer &ndash; test report</h1>
<div class="card">{fragment(rep)}<div class="rep">{pc}</div><p class="more">{MULTIPLAYER}</p></div>
<footer>{_footer(rep)} Other maps, missions and multiplayer servers will run differently.
Measured with DCS Graphics Optimizer; nothing in this report was sent anywhere.<br>
DCS Graphics Optimizer is made by Fox3 Managed Solutions &middot;
<a href="{LINKS["fox3"]}" target="_blank" rel="noopener">Fox3Servers.com</a></footer>
</main></body></html>
"""
