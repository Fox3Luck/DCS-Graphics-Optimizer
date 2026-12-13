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
