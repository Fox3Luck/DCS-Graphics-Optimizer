# DCS Graphics Optimizer - Fox3 Managed Solutions Inc.
# Created 2026-12-26. Windows sounds for a player who has the headset on and cannot see the window.


def chime(event: str) -> None:
    """A Windows sound when a test starts and when it ends (VR beta feedback, #30: with the
    headset on, the player cannot see the window), and while the test waits for a sleeping
    headset (#62). Silent where there is no sound."""
    try:
        import winsound
        winsound.MessageBeep({"start": winsound.MB_OK, "done": winsound.MB_ICONASTERISK,
                              "failed": winsound.MB_ICONHAND, "wake": winsound.MB_ICONEXCLAMATION}[event])
    except Exception:
        pass
