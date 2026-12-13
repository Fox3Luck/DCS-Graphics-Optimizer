# DCS Graphics Optimizer - Fox3 Managed Solutions Inc.
# Created 2026-12-13. Tests for 1.0.2: when the goal is out of reach, picture quality is weighed against the
# frames gained (#70).
from dcstune import model as M
from dcstune import optimize, report

from test_core import FakePC, _current

QUIET = lambda *_: None


def _run(gpu, cpu, goal, mode, cur=None):
    cur = cur or _current()
    pc = FakePC(cur, gpu, cpu)
    out = optimize.run(M.Model(78, 100, 2560, 1440), cur, "nvidia", goal, 16376, pc.measure, log=QUIET, mode=mode)
    return out, pc


def _points_lost(out):
    rec = out["recommended"]
    return max(0.0, (out["current_quality"] - rec["quality"]) / out["max_quality"] * 100)


def _rate(out):
    return optimize.fair_rate(out["mode"], out["before"]["p1_low_fps"], out["target_fps"])


def _gain(out):
    return (out["recommended"]["result"]["p1_low_fps"] / out["before"]["p1_low_fps"] - 1) * 100


def test_smoothness_still_takes_the_fastest_setup_measured():
    out, _ = _run(20, 40, 90, "smooth")
    assert not out["target_reached"] and out["recommended"]
    lows = [h["result"]["p1_low_fps"] for h in out["history"]]
    assert out["recommended"]["result"]["p1_low_fps"] == max(lows)
    assert out["traded"]["points"] >= 30            # it does give up a lot of picture, and says so


def test_balanced_does_not_strip_the_picture_for_a_few_frames():
    """The two reports behind #70: 72% and 94% of maximum picture cut to 13% for 5 and 10 FPS."""
    for gpu, cpu in ((20, 40), (25, 30)):
        smooth, _ = _run(gpu, cpu, 90, "smooth")
        out, pc = _run(gpu, cpu, 90, "balanced")
        assert not out["target_reached"]
        rec = out["recommended"]
        assert rec is not None and rec.get("fallback")
        # more picture kept than the all-out result, and every point given up paid for
        assert rec["quality"] > smooth["recommended"]["quality"] + 0.2 * out["max_quality"]
        assert _gain(out) > 3 and _gain(out) >= _rate(out) * _points_lost(out)
        assert rec["result"]["p1_low_fps"] > out["before"]["p1_low_fps"]
        # at most the two extra runs, each a setup not measured before
        assert len(pc.calls) <= 1 + optimize.MAX_CONFIRM_RUNS + optimize.MAX_FALLBACK_RUNS
        seen = [h["changes"] for h in out["history"]]
        assert all(seen.count(c) == 1 for c in seen)


def test_quality_gives_up_even_less_than_balanced():
    bal, _ = _run(20, 40, 90, "balanced")
    qual, _ = _run(20, 40, 90, "quality")
    assert qual["recommended"] is None or qual["recommended"]["quality"] >= bal["recommended"]["quality"]


def test_a_big_gain_is_still_offered_when_it_pays_for_itself():
    out, _ = _run(6, 20, 120, "balanced")           # very slow PC: the lowest settings gain almost half again
    assert out["recommended"] and _gain(out) > 30          # frames count for more this far below the goal
    assert _gain(out) >= _rate(out) * _points_lost(out)
    assert optimize.fair_rate("balanced", 17, 60) < optimize.fair_rate("balanced", 48, 72) < optimize.FAIR_TRADE["balanced"]
    assert optimize.fair_rate("smooth", 17, 60) == 0


def test_settings_are_kept_and_explained_when_no_trade_is_fair(monkeypatch):
    # No middle step exists: every faster setup costs the whole picture.
    real_choose = optimize.choose

    def only_extremes(mdl, target, vram, low_ratio=0.75, max_q=None):
        config, rung, _ = real_choose(mdl, 10_000, vram, low_ratio)      # everything at minimum
        return config, rung, True
    cur = _current()
    pc = FakePC(cur, 20, 40)
    monkeypatch.setattr(optimize, "choose", only_extremes)
    out = optimize.run(M.Model(78, 100, 2560, 1440), cur, "nvidia", 90, 16376, pc.measure, log=QUIET, mode="quality")
    assert out["recommended"] is None and out["keep_current"] and not out["target_reached"]
    oor = out["out_of_reach"]
    assert oor and oor["low"] > oor["low_before"] and oor["points"] >= 30


def test_report_says_what_was_traded_or_why_nothing_changed():
    base = {"target_reached": False, "target_fps": 72, "mode": "balanced", "mode_label": "Balanced"}
    traded = report.out_of_reach_note(dict(base, traded={"points": 12, "low_before": 48, "low_after": 56}), True)
    assert "from 48 to 56 FPS" in traded[0] and "12 points of image quality" in traded[0]
    assert "best trade measured for the Balanced choice" in traded[0]
    free = report.out_of_reach_note(dict(base, traded={"points": 0, "low_before": 48, "low_after": 53}), True)
    assert "gives up no image quality" in free[0]
    smooth = report.out_of_reach_note(dict(base, mode="smooth", mode_label="Smoothness",
                                           traded={"points": 81, "low_before": 48, "low_after": 58}), True)
    assert "smoothest result measured" in smooth[0] and "81 points" in smooth[0]
    kept = report.out_of_reach_note(dict(base, out_of_reach={"low": 58, "low_before": 48, "points": 81}), False)
    assert "your settings are kept" in kept[0] and "58 FPS" in kept[0] and "81 points" in kept[0]
    assert report.out_of_reach_note({"target_reached": True, "target_fps": 72}, True) == []
    old = report.out_of_reach_note(base, True)       # a report saved by an earlier version
    assert "smoothest result measured" in old[0]


def test_kept_note_never_sends_a_smoothness_player_to_smoothness():
    base = {"target_reached": False, "target_fps": 72, "mode": "smooth", "mode_label": "Smoothness"}
    note = report.out_of_reach_note(dict(base, out_of_reach={"low": 49, "low_before": 48, "points": 60,
                                                             "smoother": False}), False)[0]
    assert "Choose Smoothness" not in note and "no setup measured was noticeably smoother" in note
    bal = dict(base, mode="balanced", mode_label="Balanced")
    note = report.out_of_reach_note(dict(bal, out_of_reach={"low": 49, "low_before": 48, "points": 60,
                                                            "smoother": False}), False)[0]
    assert "Choose Smoothness" not in note          # nothing was faster, so picture is not the reason


def test_a_frozen_current_reading_keeps_settings_instead_of_failing():
    cur = _current()
    pc = FakePC(cur, 20, 40)
    real = pc.measure

    def measure(changes):
        r = real(changes)
        return dict(r, p1_low_fps=0.0) if changes is None else r      # the player's own run froze in its worst moment
    for mode in ("smooth", "balanced", "quality"):
        out = optimize.run(M.Model(78, 100, 2560, 1440), cur, "nvidia", 90, 16376, measure, log=QUIET, mode=mode)
        assert out["recommended"] is None and out["keep_current"]


def test_a_middle_step_the_headset_held_back_is_left_out(monkeypatch):
    cur = _current()
    pc = FakePC(cur, 20, 40)
    out0 = optimize.run(M.Model(78, 100, 2560, 1440), cur, "nvidia", 90, 16376, pc.measure, log=QUIET, mode="balanced")
    middle = out0["recommended"]["changes"]
    real = pc.measure

    def measure(changes):
        r = real(changes)
        return dict(r, held_back=True) if changes == middle else r
    out = optimize.run(M.Model(78, 100, 2560, 1440), cur, "nvidia", 90, 16376, measure, log=QUIET, mode="balanced")
    assert not out["recommended"] or out["recommended"]["changes"] != middle
    assert sum(1 for h in out["history"] if h.get("fallback")) <= optimize.MAX_FALLBACK_RUNS
