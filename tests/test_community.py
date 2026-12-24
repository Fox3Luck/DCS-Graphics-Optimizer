# DCS Graphics Optimizer - Fox3 Managed Solutions Inc.
# Created 2026-11-16. Tests that the tool sends nothing and only opens its few known pages.
"""The tool sends nothing about the player; it only opens the project's GitHub issues or Discord
channel, MissionRX or the Fox3 server page in the player's browser when they press a button."""
import re
import webbrowser
from pathlib import Path

import pytest

import dcstune
from dcstune import community, report, ui

SRC = Path(dcstune.__file__).parent


def test_only_the_known_pages_can_be_opened(monkeypatch):
    opened = []
    monkeypatch.setattr(webbrowser, "open", lambda url, *a, **k: opened.append(url) or True)
    app = ui.App(lambda: None)
    assert "GitHub" in app.handle("POST", "/api/open-link", {"which": "issues"})["message"]
    assert "Discord" in app.handle("POST", "/api/open-link", {"which": "discord"})["message"]
    assert "MissionRX" in app.handle("POST", "/api/open-link", {"which": "missionrx"})["message"]
    assert "Fox3 server" in app.handle("POST", "/api/open-link", {"which": "servers"})["message"]
    assert "Fox3Servers.com" in app.handle("POST", "/api/open-link", {"which": "fox3"})["message"]
    assert opened == ["https://github.com/Fox3Luck/DCS-Graphics-Optimizer/issues",
                      "https://discord.com/channels/814940459134484511/1571736773682274427",
                      "https://fox3servers.com/mission-reliability", "https://fox3servers.com/servers/dcs",
                      "https://fox3servers.com/"]
    for bad in ("https://example.com", "", None, "releases"):
        with pytest.raises(RuntimeError):
            app.handle("POST", "/api/open-link", {"which": bad})
    assert len(opened) == 5


def test_result_sharing_is_gone():
    app = ui.App(lambda: None)
    for path in ("/api/sharing", "/api/feedback", "/api/failure-log"):
        with pytest.raises(KeyError):
            app.handle("POST", path, {})
    assert not (SRC / "feedback.py").exists() and not (SRC / "data" / "feedback.json").exists()
    # the only address the program itself talks to is GitHub's release list (updates.py)
    for f in SRC.glob("*.py"):
        if f.name != "updates.py":
            assert "urllib.request" not in f.read_text(), f.name
    page = (SRC / "ui.html").read_text()
    assert not re.search(r"anonymous result|share-yes|fb-send|/api/sharing|/api/feedback", page)
    assert 'data-link="issues"' in page and 'data-link="discord"' in page


def test_one_multiplayer_line_in_the_window_and_the_saved_report():
    """Joe, 2026-12-24: one line under the results; the window and the saved report say the same."""
    line = ("PC tuned, but multiplayer still stutters? Check your mission with MissionRX, "
            "or run it on a Fox3 dedicated server.")
    text = lambda html: re.sub(r"<[^>]+>", "", html)
    window = (SRC / "ui.html").read_text(encoding="utf-8")
    result = window[window.index('id="result"'):window.index("Problems, questions, ideas")]
    assert text(result).count(line) == 1 and text(window).count(line) == 1
    assert 'data-link="missionrx"' in result and 'data-link="servers"' in result
    saved = report.page({"before": {}})
    assert text(saved).count(line) == 1
    assert f'href="{community.LINKS["missionrx"]}"' in saved and f'href="{community.LINKS["servers"]}"' in saved
    assert set(community.OPENED) == set(community.LINKS)


def test_the_window_and_the_saved_report_say_who_made_it():
    window = (SRC / "ui.html").read_text(encoding="utf-8")
    head = window[window.index("<h1>"):window.index('id="subtitle"')]
    assert "Made by Fox3 Managed Solutions" in head and 'data-link="fox3"' in head and "Fox3Servers.com" in head
    saved = report.page({"before": {}})
    assert "made by Fox3 Managed Solutions" in saved and 'href="https://fox3servers.com/"' in saved
