# DCS Graphics Optimizer - Fox3 Managed Solutions Inc.
# Created 2026-12-30. Tests for the optional side-by-side of DLAA, DLSS Quality and DLSS Balanced.
import pytest

from dcstune import bench, compare, model as M, prefs, report
from tests import test_vr as T

DLAA = {"graphics.Upscaling": "OFF", "graphics.AA": "DLAA"}


def _res(avg, tag="x"):
    return {"avg_fps": avg, "p1_low_fps": avg * 0.8,
            "raw": {"scenes": [{"name": "city", "shot": f"{tag}_city"}, {"name": "clouds", "shot": f"{tag}_clouds"}]}}


def test_only_the_upscaler_changes_and_the_players_own_choice_is_not_run_again():
    asked = []

    def measure(changes):
        asked.append(changes)
        return _res(100 + len(asked), f"r{len(asked)}")
    cur = dict(DLAA, **{"graphics.shadows": 3, "graphics.Sharpening": 0.4})
    rows = compare.run(cur, "nvidia", {"before": _res(80, "own"), "history": []}, measure, lambda m: None)
    assert [r["name"] for r in rows] == list(compare.NAMES)
    assert [r["yours"] for r in rows] == [True, False, False] and rows[0]["result"]["avg_fps"] == 80
    assert len(asked) == 2 and all(set(c) <= {"graphics.Upscaling", "graphics.AA", "graphics.DLSS_PerfQuality"} for c in asked)
    assert compare.shots(rows) == {f"{t}_{s}" for t in ("own", "r1", "r2") for s in ("city", "clouds")}


def test_a_candidate_counts_only_when_nothing_else_differs():
    cur = dict(DLAA, **{"graphics.shadows": 3})
    q = compare.rungs()[1]["set"]
    same, other = dict(cur, **q), dict(cur, **q, **{"graphics.shadows": 1})
    out = {"before": _res(80), "history": [{"changes": other, "result": _res(1)}, {"changes": same, "result": _res(95)}]}
    asked = []
    rows = compare.run(cur, "nvidia", out, lambda c: asked.append(c) or _res(110), lambda m: None)
    assert rows[1]["result"]["avg_fps"] == 95 and len(asked) == 1
    out["history"][1]["held_back"] = True
    assert compare._known(compare.rungs()[1], cur, out, "nvidia") is None


def test_a_failed_run_ends_the_comparison_not_the_test():
    calls = []

    def measure(changes):
        calls.append(1)
        raise bench.BenchError("DCS closed")
    rows = compare.run(DLAA, "nvidia", {"before": _res(80), "history": []}, measure, lambda m: None)
    assert len(calls) == 1 and [bool(r["result"]) for r in rows] == [True, False, False]
    assert compare.for_report(rows, {}, lambda s: s) is None              # one number is no comparison


def test_not_offered_without_dlss_or_in_a_headset():
    assert compare.offered("nvidia", False)
    assert not compare.offered("other", False) and not compare.offered("nvidia", True)


@pytest.mark.parametrize("on", [True, False])
def test_the_whole_test_with_and_without_it(tmp_path, monkeypatch, on):
    eng = T._engine(tmp_path, monkeypatch, **{"VR.enable": False})
    before_file = (tmp_path / "Config" / "options.lua").read_bytes()
    assert eng.scorecard()["compare"] == {"ok": True, "on": False}
    if on:
        assert "side-by-side" in eng.set_compare(True) and eng.scorecard()["compare"]["on"] is True
    monkeypatch.setattr(T._FakeBench, "keep_shots", set(), raising=False)
    rep = eng.optimize(False, lambda m: None)
    page = report.fragment(rep)
    assert ("DLAA and DLSS side by side" in page) is on
    assert (tmp_path / "Config" / "options.lua").read_bytes() == before_file
    if on:
        assert [r["name"] for r in rep["compared"]] == list(compare.NAMES)
        assert all(r["avg_fps"] for r in rep["compared"]) and "drawn at" in page
        assert "off" in eng.set_compare(False) and not prefs.get_pref(eng.profile, "bench_compare")


def test_the_recommendation_is_the_same_with_it(tmp_path, monkeypatch):
    got = []
    for on in (False, True):
        d = tmp_path / str(on)
        d.mkdir()
        eng = T._engine(d, monkeypatch, **{"VR.enable": False})
        if on:
            eng.set_compare(True)
        rep = eng.optimize(False, lambda m: None)
        got.append((rep.get("changes"), rep["keep_current"], rep["target_fps"], rep["before_result"]["avg_fps"]))
    assert got[0] == got[1]


def test_refused_and_left_out_when_dlss_cannot_be_used(tmp_path, monkeypatch):
    eng = T._engine(tmp_path, monkeypatch, **{"VR.enable": False, "graphics.Upscaling": "OFF", "graphics.AA": "TAA"})
    eng.info = dict(eng.info, gpu=dict(eng.info["gpu"], name="AMD Radeon RX 9070 XT"))
    assert eng.scorecard()["compare"]["ok"] is False
    with pytest.raises(ValueError, match="DLSS"):
        eng.set_compare(True)
    eng.info["bench_compare"] = True                      # switched on earlier, with another card
    log = []
    assert not eng.optimize(False, log.append).get("compared")
    assert any("comparison is left out" in line for line in log)


def test_a_screenshot_used_twice_is_shown_twice(tmp_path, monkeypatch):
    eng = T._engine(tmp_path, monkeypatch, **{"VR.enable": False})
    eng._flat_at_test = eng._flat()
    folder = tmp_path / "ScreenShots"
    folder.mkdir()
    for n in ("own_city", "own_clouds", "q_city", "q_clouds"):
        (folder / f"{n}.jpg").write_bytes(b"jpg")
    rows = [{"name": n, "yours": i == 0, "rung": r, "result": res} for i, (n, r, res) in
            enumerate(zip(compare.NAMES, compare.rungs(), (_res(80, "own"), _res(100, "q"), None)))]
    rep = {}
    monkeypatch.setattr(report, "page", lambda r: "x")
    eng._save_report_folder(rep, {"before": _res(80, "own"), "recommended": None, "compared": rows})
    assert rep["shots"][0]["before"] == "own_city.jpg" == rep["compared"][0]["shots"]["city"]
    assert rep["compared"][1]["shots"]["clouds"] == "q_clouds.jpg" and "avg_fps" not in rep["compared"][2]


def test_report_text_limit_missing_run_and_escaping():
    rep = {"fps_cap": 120, "compared": [
        {"name": "DLAA (native)", "yours": True, "render": None, "avg_fps": 90, "p1_low_fps": 70, "shots": {"city": "a.jpg"}},
        {"name": "DLSS Quality", "yours": False, "render": None, "avg_fps": 120, "p1_low_fps": 100, "shots": {"city": '"><b>.jpg'}},
        {"name": "DLSS Balanced", "yours": False, "render": None}]}
    h = "".join(report._compared(rep, lambda n: n))
    assert "yours now" in h and "at least 120" in h and "limit of 120 FPS" in h and "Not measured" in h
    assert "<b>" not in h and h.count("<figure>") == 2
    assert "are chance" in h                 # seen in the real test: Balanced 99, Quality 109, both at the limit
    rep["compared"][1]["avg_fps"] = 100
    assert "are chance" not in "".join(report._compared(rep, lambda n: n))
    assert report._compared({}, lambda n: n) == []


def test_the_window_can_switch_it(tmp_path):
    from pathlib import Path
    from dcstune import ui
    html = (Path(ui.__file__).parent / "ui.html").read_text(encoding="utf-8")
    assert 'id="compare-box"' in html and '"/api/compare"' in html
    assert M.upscale_ladder("nvidia")[0]["name"] == compare.NAMES[0] and len(compare.rungs()) == 3


@pytest.mark.parametrize("where", ["run", "shots", "for_report"])
def test_any_error_in_the_comparison_still_leaves_the_normal_report(tmp_path, monkeypatch, where):
    # review aebd33dc8f8e: only a failed DCS run was caught, so another error lost the finished test
    eng = T._engine(tmp_path, monkeypatch, **{"VR.enable": False})
    eng.set_compare(True)

    def broken(*a, **k):
        raise KeyError("changes")
    monkeypatch.setattr(compare, where, broken)
    rep = eng.optimize(False, lambda m: None)
    assert not rep.get("compared") and rep["before_result"]["avg_fps"]
    assert eng._report()["id"] == rep["id"]
    assert (eng.reports_dir() / rep["dir"] / "report.html").is_file()


def test_two_screenshots_use_two_columns():
    row = lambda n, f: {"name": n, "avg_fps": 60, "p1_low_fps": 50, "shots": {"city": f}}
    two = "".join(report._compared({"compared": [row("a", "a.jpg"), row("b", "b.jpg")]}, lambda n: n))
    three = "".join(report._compared({"compared": [row(n, n + ".jpg") for n in "abc"]}, lambda n: n))
    assert 'class="shots"' in two and 'class="shots three"' in three


def test_a_result_without_a_number_or_a_screenshot_is_left_out():
    rung = compare.rungs()[0]
    row = lambda res: {"name": "x", "yours": False, "rung": rung, "result": res}
    none = {"avg_fps": None, "raw": {"scenes": []}}
    assert compare.for_report([row(_res(80)), row(none)], {}, lambda s: s) is None
    lost = {"avg_fps": 90, "p1_low_fps": 70, "raw": {"scenes": [{"name": "city"}, {"name": "clouds", "shot": "gone"}]}}
    out = compare.for_report([row(_res(80)), row(lost)], {}, lambda s: None if s == "gone" else s)
    assert out[1]["avg_fps"] == 90 and out[1]["shots"] == {}


def test_not_in_a_headset_even_when_switched_on(tmp_path, monkeypatch):
    monkeypatch.setenv("DCSTUNE_VR_BENCH", "1")
    eng = T._engine(tmp_path, monkeypatch)
    assert eng.scorecard()["compare"]["ok"] is False
    with pytest.raises(ValueError, match="monitor"):
        eng.set_compare(True)
    eng.info["bench_compare"] = True
    assert not eng.optimize(False, lambda m: None).get("compared")


def test_the_windows_request_reaches_the_engine():
    from dcstune import ui

    class E:
        def set_compare(self, on):
            return f"got {on}"
    app = ui.App(lambda: E())
    assert app.handle("POST", "/api/compare", {"on": True}) == {"message": "got True"}
    app.job["state"] = "running"
    with pytest.raises(RuntimeError, match="running"):
        app.handle("POST", "/api/compare", {"on": True})
