# DCS Graphics Optimizer - Fox3 Managed Solutions Inc.
# Created 2026-11-16. Opens the project's GitHub issues or Discord channel in the player's browser.
"""Where players report problems and talk about the tool, and where to go when multiplayer still
stutters on a tuned PC. The tool itself sends nothing: these are pages the player opens in their own
browser."""
from __future__ import annotations

from .updates import REPO

LINKS = {
    "issues": f"https://github.com/{REPO}/issues",
    "discord": "https://discord.com/channels/814940459134484511/1571736773682274427",
    # Joe, 2026-12-24: one line under the results for pilots whose PC is tuned but multiplayer still stutters.
    "missionrx": "https://fox3servers.com/mission-reliability",
    "servers": "https://fox3servers.com/servers/dcs",
    "fox3": "https://fox3servers.com/",       # "Made by" line under the title (Joe, 2026-12-24)
}
OPENED = {
    "issues": "The project's GitHub issues are open in your browser.",
    "discord": "The Discord channel is open in your browser.",
    "missionrx": "MissionRX is open in your browser.",
    "servers": "The Fox3 server page is open in your browser.",
    "fox3": "Fox3Servers.com is open in your browser.",
}


def open_link(which: str) -> str:
    """Open one of the pages above (and nothing else) in the player's browser."""
    import webbrowser
    if which not in LINKS:
        raise RuntimeError("Unknown page.")
    webbrowser.open(LINKS[which])
    return OPENED[which]
