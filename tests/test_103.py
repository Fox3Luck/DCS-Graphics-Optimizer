# DCS Graphics Optimizer - Fox3 Managed Solutions Inc.
# Created 2026-12-13. Tests for 1.0.3: the report says when the player's V-Sync is on, because the test
# measures without it (#74).
from dcstune import report, ui


def _rep(vsync, low=72.0, after_low=None):
    rep = {"vsync": vsync, "before": {"grade": "B", "score": 80}, "before_result": {"p1_low_fps": low, "avg_fps": low * 1.3}}
    if after_low:
        rep.update(after={"grade": "A", "score": 90}, changes={"graphics.shadows": 2},
                   after_result={"p1_low_fps": after_low, "avg_fps": after_low * 1.3})
    return rep


def test_no_note_when_vsync_is_off_or_unknown():
    assert report.vsync_note(_rep(None)) == ""
    assert report.vsync_note({"before_result": {"p1_low_fps": 50}}) == ""      # a report from before 1.0.3


def test_note_says_measured_without_and_setting_left_alone():
    note = report.vsync_note(_rep({"refresh": 60}))
    assert "V-Sync is switched on" in note and "measured without it" in note
    assert "does not change your V-Sync setting" in note


def test_low_below_refresh_warns_of_stutter():
    note = report.vsync_note(_rep({"refresh": 144}, low=72))
    assert "72 FPS" in note and "below 144 FPS" in note and "stutter" in note


def test_low_at_or_above_refresh_reassures():
    note = report.vsync_note(_rep({"refresh": 60}, low=72))
    assert "at or above 60 FPS" in note and "below 60" not in note


def test_recommended_result_is_the_one_judged():
    note = report.vsync_note(_rep({"refresh": 60}, low=45, after_low=66))
    assert "at or above 60 FPS" in note


def test_unknown_refresh_rate_still_explains():
    note = report.vsync_note(_rep({"refresh": None}, low=45))
    assert "refresh rate" in note and "None" not in note


def test_note_is_in_the_report_page():
    html = report.fragment(_rep({"refresh": 60}, low=45))
    assert "V-Sync is switched on" in html
    assert "V-Sync" not in report.fragment(_rep(None, low=45))


def test_report_page_with_a_recommendation_has_the_note():
    assert "V-Sync is switched on" in report.fragment(_rep({"refresh": 144}, low=45, after_low=66))


def test_only_monitor_flying_with_vsync_on_counts():
    assert ui.vsync_on({"graphics.sync": True}) is True
    assert ui.vsync_on({"graphics.sync": True, "VR.enable": False}) is True
    assert ui.vsync_on({"graphics.sync": False}) is False
    assert ui.vsync_on({}) is False
    assert ui.vsync_on({"graphics.sync": True, "VR.enable": True}) is False      # the headset sets the pace


def test_monitor_rate_is_given_in_hz():
    note = report.vsync_note(_rep({"refresh": 144}, low=72))
    assert "144 Hz monitor" in note


def test_no_measured_low_claims_nothing():
    for low in (0, None):
        note = report.vsync_note({"vsync": {"refresh": 60}, "before_result": {"p1_low_fps": low}})
        assert "60 Hz monitor" in note and "at or above" not in note and "below 60" not in note
