"""Moves of creatures, recorded in the game by the mod itself, for looking at outside of it."""
import re
from pathlib import Path

from . import layout
from .store import Problem

END = ".moves.json.gz"
NAME = re.compile(r"^[A-Za-z0-9_-]+$")


def folders(profile, own):
    """[(minecraft version, folder)]: the manager's own folder for this mod first, then the versions, newest first."""
    where = profile.get("recordings") or "tools/recordings"
    repos = list(reversed(layout.repos(profile["path"])))
    return ([(repos[0][0], Path(own))] if repos else []) + [(v, d / where) for v, d in repos]


def listing(profile, own):
    """One recording of each creature, the first there is."""
    out, seen = [], set()
    for v, d in folders(profile, own):
        for f in sorted(d.glob("*" + END)) if d.is_dir() else []:
            name = f.name[:-len(END)]
            if NAME.match(name) and name not in seen:
                seen.add(name)
                s = f.stat()
                out.append({"name": name, "version": v, "stamp": "%d-%d" % (s.st_mtime, s.st_size)})
    return sorted(out, key=lambda r: r["name"])


def packed(profile, own, version, name):
    """The file as it is: packed, which the browser undoes."""
    if not NAME.match(name):
        raise Problem("Not a recording: %r" % name)
    for v, d in folders(profile, own):
        f = d / (name + END)
        if v == version and f.is_file():
            return f.read_bytes()
    raise Problem("That recording is gone")
