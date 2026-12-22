"""The data folder: settings, per-mod profiles, logs. It must never be inside this repository."""
import json
import os
import re
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent


class Problem(Exception):
    """A problem to show to the person as it is."""


def default_data_dir():
    env = os.environ.get("MOD_MANAGER_DATA")
    return Path(env) if env else REPO.parent / "ModManagerData"


def inside(path, folder):
    path, folder = Path(path).resolve(), Path(folder).resolve()
    return path == folder or folder in path.parents


def read_json(path, default=None):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return default
    except ValueError as e:
        raise Problem("%s is not valid JSON: %s" % (path, e))


def write_bytes(path, data):
    """Writes through a temporary file, so a crash never leaves half a file. Skips the write if nothing changed."""
    path = Path(path)
    try:
        if path.read_bytes() == data:
            return False
    except OSError:
        pass
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".tmp-")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(tmp, str(path))
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return True


def write_json(path, value):
    return write_bytes(path, (json.dumps(value, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))


class Store:
    def __init__(self, data_dir=None):
        self.dir = Path(data_dir or default_data_dir()).resolve()
        if inside(self.dir, REPO):
            raise Problem("The data folder can't be inside the program's own folder (%s): that folder is a public "
                          "repository. Set MOD_MANAGER_DATA to somewhere else." % REPO)
        self.mods_dir = self.dir / "mods"
        self.mods_dir.mkdir(parents=True, exist_ok=True)
        (self.dir / "logs").mkdir(exist_ok=True)

    def settings(self):
        return read_json(self.dir / "settings.json", {}) or {}

    def keys(self):
        found = [p.parent.name for p in self.mods_dir.glob("*/mod.json")]
        order = self.settings().get("order", [])
        return sorted(found, key=lambda k: (order.index(k) if k in order else len(order), k.lower()))

    def mod_dir(self, key):
        if not re.match(r"^[A-Za-z0-9][A-Za-z0-9 _.-]*$", key or "") or ".." in key:
            raise Problem("Not a mod name: %r" % key)
        return self.mods_dir / key

    def profile(self, key):
        p = read_json(self.mod_dir(key) / "mod.json")
        if p is None:
            raise Problem("No mod called %s" % key)
        return p

    def save_profile(self, key, profile):
        if not isinstance(profile, dict) or not profile.get("path"):
            raise Problem("A mod needs a path")
        write_json(self.mod_dir(key) / "mod.json", profile)


def quiet_flags():
    """Keeps console windows from flashing up on Windows."""
    return {"creationflags": 0x08000000} if sys.platform == "win32" else {}
