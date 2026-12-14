# DCS Graphics Optimizer - Fox3 Managed Solutions Inc.
# Created 2026-12-14. Tests for the December 21 release: what the upscaler really draws and the note when a
# recommendation trades sharpness for detail (#65).
from dcstune import model as M
from dcstune import rate, report


def _rung(name):
    return next(r for r in M.upscale_ladder("nvidia") if r["name"] == name)


def test_render_size_on_a_monitor_and_share_in_a_headset():
    opts = {"graphics.width": 2560, "graphics.height": 1440}
    assert rate._render(_rung("DLAA (native)"), opts, None) is None
    r = rate._render(_rung("DLSS Performance"), opts, None)
    assert (r["w"], r["h"], r["out_w"], r["out_h"]) == (1280, 720, 2560, 1440)
    vr = rate._render(_rung("DLSS Performance"), opts, {"headset": "h"})
    assert vr == {"scale": 0.5}                         # the per-eye size is the headset's business
    assert rate._render(_rung("DLSS Quality"), {}, None) == {"scale": 0.667}


def test_report_shows_what_is_drawn():
    assert "drawn at 1280 x 720, shown at 2560 x 1440" in report.render_text(
        {"render": {"scale": 0.5, "w": 1280, "h": 720, "out_w": 2560, "out_h": 1440}})
    assert "50% of the picture size" in report.render_text({"render": {"scale": 0.5}})
    assert report.render_text({"aa": "DLAA (native)"}) == ""


def test_sharpness_note_only_when_the_picture_gets_visibly_smaller():
    dlaa, quality = {"aa": "DLAA (native)"}, {"aa": "DLSS Quality", "render": {"scale": 0.667}}
    perf, bal = {"aa": "DLSS Performance", "render": {"scale": 0.5}}, {"aa": "DLSS Balanced", "render": {"scale": 0.58}}
    assert "trades sharpness for detail" in report.sharpness_note(dlaa, perf)
    assert "DLSS Performance" in report.sharpness_note(quality, perf) and "DLSS Quality" in report.sharpness_note(quality, perf)
    assert report.sharpness_note(dlaa, bal)
    assert report.sharpness_note(dlaa, quality) == ""       # DLSS Quality holds up
    assert report.sharpness_note(perf, perf) == ""          # the player already runs it
    assert report.sharpness_note(perf, bal) == ""           # sharper than before
    assert report.sharpness_note(dlaa, None) == "" and report.sharpness_note(dlaa, dlaa) == ""
