# DCS Graphics Optimizer - Fox3 Managed Solutions Inc.
# Created 2026-12-13. Tests for issue #75: a first measurement slowed by something else on the PC is noticed and
# repeated, and the player's own settings are never presented as a recommended change.
from dcstune import model as M
from dcstune import optimize, report

from test_core import FakePC, _current

QUIET = lambda *_: None


class SlowFirstPC(FakePC):
    """The first run of the player's own settings is held to a share of its real speed."""
    def __init__(self, *a, share=0.65, slow_runs=1, **kw):
        super().__init__(*a, **kw)
        self.share, self.slow_left = share, slow_runs

    def measure(self, changes):
        r = super().measure(changes)
        if changes is None and self.slow_left > 0:
            self.slow_left -= 1
            r = dict(r, avg_fps=r["avg_fps"] * self.share, p1_low_fps=r["p1_low_fps"] * self.share)
        return r


def _maxed():
    """A player who runs everything at the top level with DLAA, as on the test PC where #75 was seen."""
    cur = _current()
    for st in M.SETTINGS:
        cur[st["key"]] = st["levels"][-1]["v"]
    cur.update({"graphics.Upscaling": "OFF", "graphics.AA": "DLAA"})
    return cur


def _goal_between(cur, gpu, cpu, share):
    """A goal the PC holds with its own settings, but not at the slowed first reading."""
    low = FakePC(cur, gpu, cpu).measure(None)["p1_low_fps"]
    return low * (1 + share) / 2


def _run(pc, cur, goal, mode="balanced", log=QUIET):
    return optimize.run(M.Model(78, 100, 2560, 1440), cur, "nvidia", goal, 16376, pc.measure, log=log, mode=mode)


def test_slow_first_run_is_measured_again_and_the_test_starts_over():
    cur = _maxed()
    true = FakePC(cur, 78, 100).measure(None)
    pc = SlowFirstPC(cur, 78, 100)
    lines = []
    out = _run(pc, cur, _goal_between(cur, 78, 100, 0.65), log=lines.append)
    assert out.get("remeasured"), [c for c in pc.calls]
    assert abs(out["before"]["avg_fps"] - true["avg_fps"]) < 0.01          # the repeat is the baseline
    assert out["remeasured"]["avg_first"] == round(true["avg_fps"] * 0.65)
    assert pc.calls.count(None) == 2                                       # measured twice, not more
    assert out["keep_current"] and out["recommended"] is None             # the settings held the goal all along
    assert any("Measuring your current settings again" in l for l in lines)


def test_same_result_as_an_undisturbed_test():
    cur = _maxed()
    goal = _goal_between(cur, 78, 100, 0.65)
    clean = _run(FakePC(cur, 78, 100), cur, goal)
    redo = _run(SlowFirstPC(cur, 78, 100), cur, goal)
    assert redo["keep_current"] == clean["keep_current"] and redo["target_fps"] == clean["target_fps"]
    assert (redo["recommended"] or {}).get("changes") == (clean["recommended"] or {}).get("changes")
    assert "remeasured" not in clean


def test_a_repeat_that_is_just_as_slow_stands():
    cur = _maxed()
    pc = SlowFirstPC(cur, 78, 100, slow_runs=5)       # the player's settings really are that slow here
    out = _run(pc, cur, _goal_between(cur, 78, 100, 0.65))
    assert "remeasured" not in out and pc.calls.count(None) <= 2


def test_own_settings_are_never_the_recommendation():
    cur = _maxed()
    pc = SlowFirstPC(cur, 78, 100, slow_runs=5)
    out = _run(pc, cur, _goal_between(cur, 78, 100, 0.65))
    rec = out["recommended"]
    assert rec is None or any(cur.get(k) != v for k, v in rec["changes"].items())


def test_no_lighter():
    cur = _current()
    rung = M.current_rung(cur, "nvidia")
    assert optimize.no_lighter(dict(cur), rung, cur, rung)
    key = next(s for s in M.SETTINGS if M.level_index(s, cur.get(s["key"])) > 0)
    lighter = dict(cur, **{key["key"]: key["levels"][0]["v"]})
    assert not optimize.no_lighter(lighter, rung, cur, rung)
    other = dict(rung, name="DLSS Performance", render_scale=0.5)
    assert not optimize.no_lighter(dict(cur), other, cur, rung)


def test_report_says_the_first_run_was_repeated():
    note = report.remeasured_note({"remeasured": {"avg_first": 64, "low_first": 56, "avg": 98, "low": 75}})
    assert "measured twice" in note and "64 FPS" in note and "98 FPS" in note
    assert report.remeasured_note({}) == ""


def test_thorough_test_does_not_measure_the_costs_twice():
    cur = _maxed()
    pc = SlowFirstPC(cur, 78, 100)
    batches = []

    def batch(changes_list):
        batches.append(len(changes_list))
        return [pc.measure(c) for c in changes_list]

    mdl = M.Model(78, 100, 2560, 1440)
    out = optimize.run(mdl, cur, "nvidia", _goal_between(cur, 78, 100, 0.65), 16376, pc.measure, full=True,
                       log=QUIET, measure_fast=pc.measure, measure_batch=batch)
    assert out.get("remeasured")
    clean_batches = []
    pc2 = FakePC(cur, 78, 100)
    optimize.run(M.Model(78, 100, 2560, 1440), cur, "nvidia", _goal_between(cur, 78, 100, 0.65), 16376, pc2.measure,
                 full=True, log=QUIET, measure_fast=pc2.measure,
                 measure_batch=lambda cl: (clean_batches.append(len(cl)), [pc2.measure(c) for c in cl])[1])
    assert batches == clean_batches                 # the cost pass ran once, as in an undisturbed test
    assert mdl.measured                              # and what it measured is still in the model


def test_model_keeps_nothing_from_the_aborted_search():
    cur = _maxed()
    goal = _goal_between(cur, 78, 100, 0.65)
    a, b = M.Model(78, 100, 2560, 1440), M.Model(78, 100, 2560, 1440)
    _ = optimize.run(a, cur, "nvidia", goal, 16376, SlowFirstPC(cur, 78, 100).measure, log=QUIET)
    _ = optimize.run(b, cur, "nvidia", goal, 16376, FakePC(cur, 78, 100).measure, log=QUIET)
    assert set(a.__dict__) == set(b.__dict__)
    assert abs(a.calibration - b.calibration) < 1e-6 if isinstance(a.calibration, float) else a.calibration == b.calibration


def test_keeping_own_settings_says_nothing_about_a_trade():
    cur = _maxed()
    out = _run(SlowFirstPC(cur, 78, 100, slow_runs=5), cur, _goal_between(cur, 78, 100, 0.65))
    assert out["recommended"] is None and out["keep_current"]
    assert out["traded"] is None and out["out_of_reach"] is None


def test_cost_at_the_frame_rate_limit_is_not_trusted_even_when_the_first_run_was_slow():
    """The first run measured 64 FPS; the batch ran at the PC's real speed and one change sat at the
    120 FPS limit. Rebuilt on the slow first run it looks well under the limit; its own time decides."""
    cur = _maxed()
    mdl = M.Model(78, 100, 2560, 1440)
    rung = M.current_rung(cur, "nvidia")
    lines = []

    def batch(changes_list):
        return [{"avg_fps": 100.0 if c is None else 120.0} for c in changes_list]

    batchable = [s for s in M.SETTINGS if s.get("measure") is not False and not s.get("restart")]
    assert batchable
    optimize._measure_costs(mdl, cur, rung, {"avg_fps": 64.0}, lambda c: {"avg_fps": 100.0}, None,
                            lines.append, batch, fps_cap=120.0)
    assert not any(s["key"] in mdl.measured for s in batchable)
    assert any("reached the test's limit" in l for l in lines)


def _weak(cur):
    """A PC that cannot hold the goal with the player's settings: every setup the search tries is lighter."""
    return FakePC(cur, 30, 60), SlowFirstPC(cur, 30, 60)


def test_end_of_test_recheck_catches_a_slow_first_run_on_a_pc_that_needs_lighter_settings():
    cur = _maxed()
    clean_pc, slow_pc = _weak(cur)
    true = clean_pc.measure(None); clean_pc.calls.clear()
    goal = true["p1_low_fps"] * 1.6                    # out of reach for the player's settings either way
    lines = []
    out = _run(slow_pc, cur, goal, log=lines.append)
    assert out.get("remeasured"), lines
    assert abs(out["before"]["avg_fps"] - true["avg_fps"]) < 0.01
    assert any("Checking your current settings once more" in l for l in lines)
    clean = _run(clean_pc, cur, goal)
    assert (out["recommended"] or {}).get("changes") == (clean["recommended"] or {}).get("changes")
    assert out["keep_current"] == clean["keep_current"]


def test_end_of_test_recheck_costs_one_short_run_when_nothing_is_wrong():
    cur = _maxed()
    pc, _ = _weak(cur)
    fast = []
    out = optimize.run(M.Model(78, 100, 2560, 1440), cur, "nvidia", 200, 16376, pc.measure, log=QUIET,
                       measure_fast=lambda c: (fast.append(c), pc.measure(c))[1])
    assert fast == [None] and "remeasured" not in out
    assert pc.calls.count(None) == 2                   # the first run and the short check, nothing more


def test_no_end_of_test_recheck_after_a_repeat_already_stood_or_at_the_limit():
    cur = _maxed()
    pc = SlowFirstPC(cur, 78, 100, slow_runs=5)       # a no-lighter setup triggers the repeat, which stands
    fast = []
    _ = optimize.run(M.Model(78, 100, 2560, 1440), cur, "nvidia", _goal_between(cur, 78, 100, 0.65), 16376,
                     pc.measure, log=QUIET, measure_fast=lambda c: (fast.append(c), pc.measure(c))[1])
    assert pc.calls.count(None) == 2 and fast == []    # the repeat already stood: no short check on top
    capped = FakePC(cur, 400, 400)
    fast2 = []
    _ = optimize.run(M.Model(78, 100, 2560, 1440), cur, "nvidia", 60, 16376,
                     lambda c: dict(capped.measure(c), avg_fps=120.0, p1_low_fps=110.0), log=QUIET, fps_cap=120.0,
                     measure_fast=lambda c: (fast2.append(c), capped.measure(c))[1])
    assert fast2 == []                                 # at the test's limit the first run says "at least"


def test_in_a_headset_the_end_check_is_a_full_run_and_is_its_own_repeat():
    cur = _maxed()
    _, slow_pc = _weak(cur)
    fast = []
    out = optimize.run(M.Model(78, 100, 2560, 1440), cur, "nvidia", 90, 16376, slow_pc.measure, log=QUIET,
                       measure_fast=lambda c: (fast.append(c), slow_pc.measure(c))[1], vr_hz=90.0, steps=[90, 45])
    assert fast == []                                  # the short run is not used in a headset
    assert out.get("remeasured") and slow_pc.calls.count(None) == 2      # first run + one full check, no third


# ---- 1.0.5: the end check also questions a first run whose 1% low alone was hit (Joe, 2026-12-15)
class LowHitchPC(FakePC):
    """The listed runs of the player's own settings (1 = the first) hold one hitch: a normal average, a
    1% low cut to `share`. Seen on the test PC: a cold first run at 37 and 48 FPS, then 68 to 77."""
    def __init__(self, *a, share=0.5, hitched=(1,), **kw):
        super().__init__(*a, **kw)
        self.share, self.hitched, self.own_runs = share, set(hitched), 0

    def measure(self, changes):
        r = super().measure(changes)
        if changes is None:
            self.own_runs += 1
            if self.own_runs in self.hitched:
                r = dict(r, p1_low_fps=r["p1_low_fps"] * self.share)
        return r


def _low_run(pc, cur, goal, log=QUIET, **kw):
    return optimize.run(M.Model(78, 100, 2560, 1440), cur, "nvidia", goal, 16376, pc.measure, log=log,
                        measure_fast=pc.measure, **kw)


def test_end_check_catches_a_first_run_with_only_a_bad_low():
    cur = _maxed()
    true = FakePC(cur, 78, 100).measure(None)
    goal = true["p1_low_fps"] * 0.8                    # held by the settings, missed by the hitched first run
    lines = []
    out = _low_run(LowHitchPC(cur, 78, 100), cur, goal, log=lines.append)
    assert out.get("remeasured"), lines
    assert abs(out["before"]["p1_low_fps"] - true["p1_low_fps"]) < 0.01      # the report shows the repeat
    assert out["keep_current"] and out["target_reached"]
    assert any("smoother in its worst moments" in l for l in lines)
    assert any("in the worst moments, where the first run showed" in l for l in lines)


def test_small_low_differences_do_not_trigger_a_repeat():
    cur = _maxed()
    pc = LowHitchPC(cur, 78, 100, share=0.85)          # 1/0.85 = 1.18: under the 1.25 bar
    out = _low_run(pc, cur, FakePC(cur, 78, 100).measure(None)["p1_low_fps"] * 0.8)
    assert "remeasured" not in out and pc.own_runs == 2      # the first run and the short check only


def test_a_low_the_full_repeat_does_not_confirm_stands():
    cur = _maxed()
    pc = LowHitchPC(cur, 78, 100, hitched=(1, 3))      # the short check is clean, the full repeat hitches again
    lines = []
    out = _low_run(pc, cur, FakePC(cur, 78, 100).measure(None)["p1_low_fps"] * 0.8, log=lines.append)
    assert "remeasured" not in out and pc.own_runs == 3
    assert any("did not confirm" in l for l in lines)


def test_no_low_check_in_a_headset():
    cur = _maxed()
    pc = LowHitchPC(cur, 78, 100)
    out = optimize.run(M.Model(78, 100, 2560, 1440), cur, "nvidia", 45, 16376, pc.measure, log=QUIET,
                       measure_fast=pc.measure, vr_hz=90.0, steps=[90, 45])
    assert "remeasured" not in out
