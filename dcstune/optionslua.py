# DCS Graphics Optimizer - Fox3 Managed Solutions Inc.
# Created 2026-11-10. Reads and writes DCS options.lua without disturbing the rest of the file; backups and undo.
"""Byte-preserving reader/writer for DCS ``options.lua``.

DCS writes the file as ``options = { ["section"] = { ["key"] = value, ... }, ... }``
with tab indentation and sorted keys. We never re-serialize the whole file: only the
value text of scalar keys directly inside a top-level section is replaced, so every
other byte (plugins, views, line endings) is left exactly as DCS wrote it.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import time
from pathlib import Path

_SECTION_RE = re.compile(r'^\t\["([^"]+)"\] = \{\s*$')
_ENTRY_RE = re.compile(r'^(\t\t\["([^"]+)"\] = )(.*?)(,?)(\r?\n?)$')
_SECTION_END_RE = re.compile(r'^\t\},?\s*$')

JOURNAL_NAME = "dcstune-journal.json"
BACKUP_PREFIX = "options.lua.dcstune-bak-"


def parse_value(text: str):
    text = text.strip()
    if text == "true":
        return True
    if text == "false":
        return False
    if len(text) >= 2 and text[0] == '"' and text[-1] == '"':
        return text[1:-1].replace('\\"', '"').replace("\\\\", "\\")
    try:
        return int(text)
    except ValueError:
        return float(text)  # raises ValueError for tables / unknown syntax


def format_value(value) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if value.is_integer():
            return str(int(value))
        return "%.14g" % value
    if isinstance(value, str):
        # Escape everything that could end the Lua string early: backslash, quote and every control
        # character, including line breaks (1.0 review).
        out = []
        for ch in value:
            if ch in ('\\', '"'):
                out.append('\\' + ch)
            elif ord(ch) < 32 or ord(ch) == 127:
                out.append('\\%03d' % ord(ch))
            else:
                out.append(ch)
        return '"' + "".join(out) + '"'
    raise TypeError(f"unsupported options.lua value: {value!r}")


class Options:
    def __init__(self, text: str):
        self._lines = text.splitlines(keepends=True)
        self._index: dict[str, dict[str, int]] = {}
        self._bounds: dict[str, tuple[int, int]] = {}
        self._scan()

    # -- loading -----------------------------------------------------------
    @classmethod
    def load(cls, path) -> "Options":
        raw = Path(path).read_bytes()
        return cls(raw.decode("utf-8", errors="surrogateescape"))

    def _scan(self) -> None:
        self._index.clear()
        self._bounds.clear()
        section, start = None, 0
        for i, line in enumerate(self._lines):
            if section is None:
                m = _SECTION_RE.match(line)
                if m:
                    section, start = m.group(1), i
                    self._index[section] = {}
                continue
            if _SECTION_END_RE.match(line):
                self._bounds[section] = (start, i)
                section = None
                continue
            m = _ENTRY_RE.match(line)
            if m and not m.group(3).rstrip().endswith("{"):
                self._index[section][m.group(2)] = i
        if not self._index:
            raise ValueError("not a DCS options.lua (no sections found)")

    # -- reading -----------------------------------------------------------
    def sections(self) -> list[str]:
        return list(self._index)

    def section(self, name: str) -> dict:
        out = {}
        for key, i in self._index.get(name, {}).items():
            try:
                out[key] = parse_value(_ENTRY_RE.match(self._lines[i]).group(3))
            except ValueError:
                pass
        return out

    def get(self, section: str, key: str, default=None):
        i = self._index.get(section, {}).get(key)
        if i is None:
            return default
        try:
            return parse_value(_ENTRY_RE.match(self._lines[i]).group(3))
        except ValueError:
            return default

    # -- writing -----------------------------------------------------------
    def set(self, section: str, key: str, value) -> None:
        if section not in self._bounds:
            raise KeyError(f"section {section!r} not in options.lua")
        text = format_value(value)
        i = self._index[section].get(key)
        if i is not None:
            m = _ENTRY_RE.match(self._lines[i])
            self._lines[i] = f"{m.group(1)}{text}{m.group(4)}{m.group(5)}"
            return
        # New key: insert in DCS's sorted position, copying the file's line ending. Only plain names:
        # options.lua is executed as Lua, so a key must never carry quotes or code (red-team review 2026-11-30).
        if not re.fullmatch(r"[A-Za-z0-9_]+", key):
            raise ValueError(f"refusing to write an unusual setting name: {key!r}")
        start, end = self._bounds[section]
        eol = "\r\n" if self._lines[start].endswith("\r\n") else "\n"
        pos = end
        for other, j in sorted(self._index[section].items(), key=lambda kv: kv[1]):
            if other > key:
                pos = j
                break
        self._lines.insert(pos, f'\t\t["{key}"] = {text},{eol}')
        self._scan()

    def remove(self, section: str, key: str) -> None:
        """Take a single setting out again (one the tool added)."""
        i = self._index.get(section, {}).get(key)
        if i is not None:
            del self._lines[i]
            self._scan()

    def update(self, changes: dict) -> None:
        """changes: {"graphics.shadows": 3, "VR.pixel_density": 1.2}"""
        for dotted, value in changes.items():
            section, key = dotted.split(".", 1)
            self.set(section, key, value)

    def closed(self) -> bool:
        """Does the file end where a complete options.lua ends? (A section cut short never closes.)"""
        text = "".join(self._lines).rstrip()
        return set(self._index) == set(self._bounds) and text.endswith("}")

    def dumps(self) -> bytes:
        return "".join(self._lines).encode("utf-8", errors="surrogateescape")

    def save(self, path) -> None:
        atomic_write(Path(path), self.dumps())


# -- file safety -------------------------------------------------------------
def sha256(path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def atomic_write(path: Path, data: bytes) -> None:
    # A fresh, exclusively created temp file every time: a fixed name could be pre-planted as a link to
    # another file, which open(..., "wb") would then overwrite (red-team review 2026-11-30).
    import tempfile
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", suffix=".dcstune-tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def backup(options_path) -> Path:
    """Copy options.lua to a timestamped backup beside it; returns the backup path."""
    src = Path(options_path)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    dst = src.with_name(BACKUP_PREFIX + stamp)
    n = 1
    while dst.exists():
        dst = src.with_name(f"{BACKUP_PREFIX}{stamp}-{n}")
        n += 1
    atomic_write(dst, src.read_bytes())
    return dst


def list_backups(options_path) -> list[Path]:
    return sorted(Path(options_path).parent.glob(BACKUP_PREFIX + "*"))


class SettingsUncertain(RuntimeError):
    """An interrupted test left settings the optimizer can't confirm are the player's own."""


class TrialSession:
    """Guards the player's options.lua while trial settings are written to it.

    ``begin`` stores the original bytes and a journal; ``end`` puts them back. If the
    app or the PC dies in between, ``recover`` (called at every start) restores them.
    """

    def __init__(self, options_path):
        self.path = Path(options_path)
        self.journal = self.path.with_name(JOURNAL_NAME)
        self.saved = self.path.with_name("options.lua.dcstune-original")
        self._end_lock = threading.Lock()

    def begin(self) -> None:
        if self.journal.exists():
            got = recover(self.path, keep_player_edits=True)
            if got in ("missing", "suspect"):
                # The file may still hold values from the interrupted test: never take it as the new
                # original without the player looking first (1.0 review).
                raise SettingsUncertain(got)
        original = self.path.read_bytes()
        atomic_write(self.saved, original)
        atomic_write(self.journal, json.dumps({
            "original": self.saved.name,
            "sha256": hashlib.sha256(original).hexdigest(),
            "started": time.time(),
            "tried": {},
        }).encode())

    def note_values(self, changes: dict) -> None:
        """Record values the tool puts into DCS (in the file or in the running game), so a
        later recovery can tell them apart from changes the player made (#15)."""
        info = json.loads(self.journal.read_text())
        tried = info.setdefault("tried", {})
        for k, v in changes.items():
            vals = tried.setdefault(k, [])
            if json.dumps(v) not in vals:
                vals.append(json.dumps(v))
        atomic_write(self.journal, json.dumps(info).encode())

    def write_trial(self, changes: dict) -> None:
        if not self.journal.exists():
            raise RuntimeError("TrialSession.begin() not called")
        self.note_values(changes)
        opts = Options(self.saved.read_bytes().decode("utf-8", errors="surrogateescape"))
        opts.update(changes)
        opts.save(self.path)

    def end(self) -> None:
        """Put the original back. Safe to call more than once and from more than one thread (the test's
        own end, a DCS crash, the window closing, program exit): after the first call it does nothing."""
        with self._end_lock:
            recover(self.path)

    def __enter__(self):
        self.begin()
        return self

    def __exit__(self, *exc):
        self.end()
        return False


def _norm(v):
    """1 and 1.0 (and "1" from a file) are the same value the test tried."""
    if isinstance(v, bool):
        return v
    try:
        return float(v)
    except (TypeError, ValueError):
        return v


def _without_test_values(current: bytes, original: bytes, tried: dict) -> bytes | None:
    """The current file with only the test's own values taken out again: a setting that still holds a value
    the test tried goes back to the original. Everything else stays as it is now, in every section, because
    the player or DCS may have changed it since (#58: an old record brought back a months-old file). None
    when the current file is not a complete options.lua."""
    try:
        cur = Options(current.decode("utf-8", errors="surrogateescape"))
        orig = Options(original.decode("utf-8", errors="surrogateescape"))
    except ValueError:
        return None
    if not {"graphics", "VR"} & set(cur.sections()) or not cur.closed():
        return None                         # cut short, for example by a power loss while DCS was saving
    for dotted, vals in (tried or {}).items():
        sec, key = dotted.split(".", 1)
        if key not in cur.section(sec):
            continue
        now, was = _norm(cur.get(sec, key)), orig.section(sec).get(key)
        if json.dumps(now) not in {json.dumps(_norm(json.loads(x))) for x in vals}:
            continue                        # the player's own choice
        if was is None:
            cur.remove(sec, key)
        elif now != _norm(was):
            cur.set(sec, key, was)
    return cur.dumps()


def _same_settings(a: bytes, b: bytes) -> bool:
    lines = lambda d: [x.strip() for x in d.splitlines() if x.strip()]
    return lines(a) == lines(b)


def _keep_copy(path: Path, data: bytes, prefix: str = BACKUP_PREFIX) -> Path:
    """Save `data` beside options.lua under a new, dated name."""
    stamp = time.strftime("%Y%m%d-%H%M%S")
    dst, n = path.with_name(prefix + stamp), 1
    while dst.exists():
        dst = path.with_name(f"{prefix}{stamp}-{n}")
        n += 1
    atomic_write(dst, data)
    return dst


def _set_aside(journal: Path, why: str) -> None:
    """Keep a journal we will not act on, renamed so it is not read again (records are kept, never deleted)."""
    try:
        journal.replace(journal.with_name(f"{journal.name}.{why}-{time.strftime('%Y%m%d-%H%M%S')}"))
    except OSError:
        pass


def recover(options_path, keep_player_edits: bool = False) -> str | bool:
    """Close a trial session that was left open (the tool or the PC stopped mid-test).

    Normally the original options.lua is put back ("restored"). With keep_player_edits, if anything else in
    the file has changed since then, the current file stays and only the test's own values are taken out of
    it; the file as it was found is kept as an Undo backup ("kept"). A current file that is cut
    short is saved aside and the original put back ("damaged"). When the saved original is gone or the journal cannot be
    trusted, nothing is changed and the journal is set aside ("missing" / "suspect"). False: nothing to
    recover. It never raises for a bad journal, so the program always opens (1.0 review)."""
    path = Path(options_path)
    journal = path.with_name(JOURNAL_NAME)
    if not journal.exists():
        return False
    try:
        info = json.loads(journal.read_text())
        if not isinstance(info, dict):
            raise ValueError("journal is not an object")
    except Exception:
        _set_aside(journal, "unreadable")
        return "suspect"
    # Only ever our own saved-original file: a tampered journal must not point at options.lua itself or
    # any other file in Config (red-team review 2026-11-30).
    if info.get("original") != path.name + ".dcstune-original":
        _set_aside(journal, "unexpected")
        return "suspect"
    try:
        return _restore(path, journal, info, keep_player_edits)
    except Exception:
        # Anything unexpected (a file that can't be read, a damaged options.lua): change nothing more, keep
        # the record, and let the program open (1.0 review).
        _set_aside(journal, "error")
        return "suspect"


def _restore(path: Path, journal: Path, info: dict, keep_player_edits: bool) -> str:
    saved = path.with_name(info["original"])
    if not saved.exists():
        # The only copy of the player's own settings is gone: do not pretend it was restored, and do not
        # throw away the record of the interrupted test.
        _set_aside(journal, "no-original")
        return "missing"
    data = saved.read_bytes()
    if hashlib.sha256(data).hexdigest() != info.get("sha256"):
        _set_aside(journal, "hash-mismatch")
        return "suspect"
    outcome = "restored"
    current = path.read_bytes() if path.exists() else b""
    if keep_player_edits and current.strip():
        cleaned = _without_test_values(current, data, info.get("tried", {}))
        if cleaned is None:
            _keep_copy(path, current, "options.lua.dcstune-damaged-")      # not an Undo step, but never lost
            outcome = "damaged"
        elif not _same_settings(cleaned, data):
            # The file changed since the test in some other way: keep it, with only the test's values taken
            # out. Both files are saved first: this one as the Undo step, the older one for the record (#58).
            _keep_copy(path, current)
            _keep_copy(path, data, "options.lua.dcstune-before-test-")
            data, outcome = cleaned, "kept"
    atomic_write(path, data)
    saved.unlink(missing_ok=True)
    journal.unlink(missing_ok=True)
    return outcome
