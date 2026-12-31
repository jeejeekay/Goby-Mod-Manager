"""The master copy of a mod's art: import, history, changes, and export to every version and loader.

Each asset has an id like "textures/item/thing.png". Its master file is mods/<key>/art/<id> in the data folder.
state.json remembers, for every asset, the places it goes to and what was last put there (git blob hashes, so they
can be compared with what git has). Only the master is edited; the mod's own folders are only written by export().
"""
import fnmatch
import hashlib
import os
import re
import subprocess
import threading
import time
from pathlib import Path

from . import layout, pixels
from .lang import Lang
from .store import Problem, quiet_flags, read_json, write_bytes, write_json

TEXT = (".mcmeta", ".json")


def blob(data, name=""):
    if name.lower().endswith(TEXT):
        data = data.replace(b"\r\n", b"\n")
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def read(path):
    try:
        return Path(path).read_bytes()
    except OSError:
        return None


KNOWN = {}      # (folder, commit) -> what git_blobs found; a commit never changes


def git_blobs(repo, folder):
    """{file path: hash in the last commit} for the files under folder."""
    from .release import head, root
    at = (str(folder), head(repo))
    if at in KNOWN:
        return KNOWN[at]
    try:
        r = subprocess.run(["git", "-C", str(repo), "ls-tree", "-r", "-z", "--full-name", "HEAD", "--", str(folder)],
                           capture_output=True, timeout=60, **quiet_flags())
    except (OSError, subprocess.TimeoutExpired):
        return {}
    base = root(repo)
    if r.returncode or not base:
        return {}
    out = {}
    for line in r.stdout.split(b"\0"):
        if b"\t" in line:
            meta, name = line.split(b"\t", 1)
            out[base / name.decode("utf-8", "replace")] = meta.split()[2].decode()
    for old in [k for k in list(KNOWN) if k[0] == at[0]]:
        KNOWN.pop(old, None)
    KNOWN[at] = out
    return out


class Art:
    def __init__(self, store, key):
        self.store, self.key = store, key
        self.dir = store.mod_dir(key)
        self.master = self.dir / "art"
        self.history = self.dir / "history"
        self.lock = threading.RLock()
        self.state = read_json(self.dir / "state.json") or {"assets": {}, "incoming": {}, "imported": False}
        self.stats = {}
        self.pending_new = {}
        self.lang = Lang(self)

    # ---- where things go ------------------------------------------------------------------------------------
    @property
    def profile(self):
        return self.store.profile(self.key)

    def targets(self, profile=None):
        """{target: {root name: (folder, accepts)}}. A target is "<version>/<module>", "extra/<name>" or "folder"."""
        p = profile or self.profile
        mod_id, extra = p.get("mod_id", ""), p.get("extra_roots", [])
        out = {}
        for ver, repo in layout.repos(p["path"]):
            for m in layout.modules(repo):
                roots = {n: (d, ok) for n, d, ok in layout.art_roots(repo / m, mod_id, extra)}
                if roots:
                    out["%s/%s" % (ver, m)] = roots
        for b in p.get("extra_branches", []):
            clone = self.dir / "branches" / b["branch"]
            if clone.is_dir():
                for t in sorted(clone.rglob("textures")):
                    if t.is_dir() and t.parent.name == mod_id and t.parent.parent.name == "assets":
                        where = t.parent.parent.parent.relative_to(clone).as_posix()
                        out["extra/%s/%s" % (b["branch"], where)] = {
                            "textures": (t, lambda r: r.lower().endswith(layout.ART))}
        # A hand-made folder of textures next to the versions ("textures", "models"): kept the same as the master.
        beside = {}
        for root in {r for t in out.values() for r in t}:
            d = Path(p["path"]) / root
            if root != "other-images" and layout.repos(p["path"])[0][1] != Path(p["path"]) and d.is_dir():
                kinds = next(t[root][1] for t in out.values() if root in t)
                beside[root] = (d, kinds)
        if beside:
            out["folder"] = beside
        return out

    def hidden(self, aid, profile):
        return any(fnmatch.fnmatchcase(aid, g) for g in profile.get("hide", []) + self.made_patterns(profile))

    def made_patterns(self, profile):
        """Files made by shine rules are not assets of their own."""
        out = []
        for r in profile.get("shine", []):
            pat = r["output"].replace("{n}", "[0-9]*").replace("{name}", "*")
            out.append("*/" + pat + ".png")
            if r.get("still"):
                out.append("*/" + r["still"].replace("{name}", "*") + ".png")
        return out

    # ---- import ---------------------------------------------------------------------------------------------
    def scan(self, profile=None):
        """{asset id: {target: (path, hash)}} for the mod's folders as they are now."""
        p = profile or self.profile
        out = {}
        for target, roots in self.targets(p).items():
            for root, (folder, ok) in roots.items():
                for at, _, names in os.walk(folder):
                    inner = os.path.relpath(at, folder).replace(os.sep, "/")
                    for n in names:
                        rel = n if inner == "." else inner + "/" + n
                        aid = root + "/" + rel
                        if ok(rel) and not self.hidden(aid, p):
                            f = Path(at) / n
                            out.setdefault(aid, {})[target] = (f, self.file_hash(f))
        return out

    def file_hash(self, f):
        """Hash of a file, remembered by size and time, so looking twice costs nothing."""
        try:
            s = f.stat()
        except OSError:
            return None
        k, sig = str(f), (s.st_size, s.st_mtime_ns)
        if self.stats.get(k, (None,))[0] != sig:
            data = read(f)
            self.stats[k] = (sig, blob(data, f.name) if data is not None else None)
        return self.stats[k][1]

    def import_art(self, log=print):
        """Makes the master copy, or adds what is new since last time. Never overwrites a master file."""
        with self.lock:
            p = self.profile
            found = self.scan(p)
            assets = self.state["assets"]
            order = {t: i for i, t in enumerate(self.targets(p))}

            def newest(ts):
                return max(ts, key=lambda t: (t == "folder", not t.startswith("extra/"), order[t]))
            known = {}   # (target, place) -> asset
            for aid, a in assets.items():
                for t, place in a["places"].items():
                    known[(t, place)] = aid
            added = joined = variants = 0
            fresh = {}
            for aid, places in found.items():
                left = {t: v for t, v in places.items() if (t, aid) not in known}
                if not left:
                    continue
                if aid in assets:   # a new version or loader has this file too
                    for t, (f, h) in left.items():
                        assets[aid]["places"][t] = aid
                        assets[aid]["put"][t] = h
                        joined += 1
                    continue
                fresh[aid] = left
            # Same picture under another name, in versions that don't have the first name: one asset, several names.
            by_hash = {}
            for aid in sorted(fresh, key=lambda i: -max(order[t] for t in fresh[i] if t != "folder")
                              if any(t != "folder" for t in fresh[i]) else 0):
                hashes = {h for _, h in fresh[aid].values()}
                first = by_hash.get(next(iter(hashes))) if len(hashes) == 1 else None
                if first and aid.endswith(".png") and not set(assets[first]["places"]) & set(fresh[aid]):
                    for t, (f, h) in fresh[aid].items():
                        assets[first]["places"][t] = aid
                        assets[first]["put"][t] = h
                    joined += len(fresh[aid])
                    continue
                groups = {}
                for t, (f, h) in fresh[aid].items():
                    groups.setdefault(h, []).append(t)
                main = newest(list(fresh[aid]))
                main_hash = fresh[aid][main][1]
                if "folder" in fresh[aid]:   # the hand-made folder already went over every version
                    groups = {main_hash: list(fresh[aid])}
                for h, ts in groups.items():
                    name = aid
                    if h != main_hash:       # this version has its own drawing of it
                        root, rel = aid.split("/", 1)
                        ver, _, part = newest(ts).partition("/")
                        name = "only-%s/%s/%s" % (ver, root, rel)
                        if name in assets:   # the loaders of one version differ too
                            name = "only-%s-%s/%s/%s" % (ver, part, root, rel)
                        variants += 1
                    src = fresh[aid][main][0] if h == main_hash else fresh[aid][newest(ts)][0]
                    data = read(src)
                    write_bytes(self.master / name, data)
                    self.remember(name, data)
                    assets[name] = {"places": {t: aid for t in ts}, "put": {t: fresh[aid][t][1] for t in ts},
                                    "base": h}
                    added += 1
                    if name == aid:
                        by_hash[h] = aid
            self.state["imported"] = True
            self.save()
            log("%d new assets, %d more places, %d drawn differently in some versions" % (added, joined, variants))
            return {"added": added, "joined": joined, "variants": variants}

    def save(self):
        write_json(self.dir / "state.json", self.state)

    # ---- history --------------------------------------------------------------------------------------------
    def remember(self, aid, data):
        """Keeps this version of an asset, once."""
        h = blob(data, aid)[:12]
        folder = self.history / aid
        if folder.is_dir() and any(f.stem.endswith(h) for f in folder.iterdir()):
            return
        write_bytes(folder / (time.strftime("%Y-%m-%d_%H%M%S_") + h + Path(aid).suffix), data)

    def has(self, aid, h):
        """Whether the history holds this version."""
        folder = self.history / aid
        return folder.is_dir() and any(f.stem.endswith(h[:12]) for f in folder.iterdir())

    def versions(self, aid):
        self.check(aid)
        folder = self.history / aid
        out = []
        for f in sorted(folder.iterdir(), reverse=True) if folder.is_dir() else []:
            m = re.match(r"(\d{4}-\d\d-\d\d)_(\d\d)(\d\d)(\d\d)_([0-9a-f]{12})", f.name)
            if m:
                out.append({"hash": m.group(5), "when": "%s %s:%s" % m.group(1, 2, 3)})
        return out

    def old(self, aid, h):
        self.check(aid)
        if not re.match(r"^[0-9a-f]{12,40}$", h or ""):
            raise Problem("Not a version")
        for f in (self.history / aid).iterdir() if (self.history / aid).is_dir() else []:
            if f.stem.endswith(h[:12]):
                return f.read_bytes()
        raise Problem("That version isn't in the history")

    def restore(self, aid, h):
        with self.lock:
            data = self.old(aid, h)
            now = read(self.master / aid)
            if now is not None:
                self.remember(aid, now)
            write_bytes(self.master / aid, data)

    def check(self, aid):
        if not aid or "\\" in aid or aid.startswith("/") or ".." in aid.split("/") or ":" in aid:
            raise Problem("Not an asset: %r" % aid)

    # ---- changes --------------------------------------------------------------------------------------------
    def look(self):
        """Compares the master files with what was last exported. Adds new saves to the history."""
        with self.lock:
            p, out = self.profile, []
            assets = self.state["assets"]
            seen = set()
            now = time.time()
            targets = None
            for f in self.master.rglob("*") if self.master.is_dir() else []:
                aid = f.relative_to(self.master).as_posix()
                if not f.is_file() or f.name.startswith(".tmp-"):
                    continue
                a = assets.get(aid)
                if a is None:
                    targets = targets or self.targets(p)
                if a is None and (not self.is_art(aid, targets) or self.hidden(aid, p)):
                    continue   # working files (.xcf, .psd...) may live next to the sprites
                seen.add(aid)
                h = self.file_hash(f)
                if a and h == a["base"]:
                    continue
                if now - f.stat().st_mtime < 0.7:
                    continue   # still being saved
                if self.pending_new.get(aid) != h:
                    data = read(f)
                    if data is None or (aid.endswith(".png") and not pixels.complete(data)):
                        continue
                    self.remember(aid, data)
                    self.pending_new[aid] = h
                out.append({"id": aid, "kind": "changed" if a else "new", "hash": h[:12],
                            "before": a["base"][:12] if a else None, "places": len(a["places"]) if a else 0})
            for aid in assets:
                if aid not in seen:
                    out.append({"id": aid, "kind": "missing", "hash": None, "before": assets[aid]["base"][:12],
                                "places": len(assets[aid]["places"])})
            return sorted(out, key=lambda c: c["id"])

    def is_art(self, aid, targets):
        root, _, rel = aid.partition("/")
        if root.startswith("only-"):
            return False
        return any(root in roots and roots[root][1](rel) for roots in targets.values())

    def listing(self):
        changed = {c["id"]: c["kind"] for c in self.look()}
        ids = set(self.state["assets"]) | set(changed)
        out = []
        for aid in sorted(ids, key=lambda i: (i.startswith("only-"), not i.startswith("textures/"), i)):
            f = self.master / aid
            a = self.state["assets"].get(aid)
            h = self.file_hash(f) or ""
            out.append({"id": aid, "change": changed.get(aid), "hash": h[:12],
                        "places": len(a["places"]) if a else 0, "names": sorted(set(a["places"].values())) if a else []})
        return out

    # ---- edits made outside the master ----------------------------------------------------------------------
    def outside(self):
        """Art in the mod's folders that is neither what was exported nor what git has: {asset: {hash: [targets]}}"""
        with self.lock:
            p = self.profile
            targets = self.targets(p)
            commits = {}
            out, news = {}, False
            for aid, a in self.state["assets"].items():
                for t, place in a["places"].items():
                    f = self.place(targets, t, place)
                    h = self.file_hash(f) if f else None
                    if not h or h == a["put"].get(t) or h == a["base"] or h == self.file_hash(self.master / aid):
                        continue
                    if t != "folder":
                        root = targets[t][place.split("/", 1)[0]][0]
                        if root not in commits:
                            commits[root] = git_blobs(root, root)
                        if commits[root].get(f.resolve()) == h:
                            # Git put its own copy back? Or did a pull outside the manager bring a new one?
                            seen = a.get("github", {})
                            if h == seen[t] if t in seen else h not in self.state["incoming"].get(aid, {}) and self.has(aid, h):
                                continue
                            if aid.endswith(".png") and pixels.same_picture(read(f), read(self.master / aid) or b""):
                                continue
                            self.state["incoming"].setdefault(aid, {}).setdefault(h, []).append(t)
                            news = True
                    if h not in out.get(aid, {}):
                        self.remember(aid, read(f))
                    out.setdefault(aid, {}).setdefault(h, []).append(t)
            for aid, found in self.state["incoming"].items():
                for h, ts in found.items():
                    if h != self.file_hash(self.master / aid):
                        for t in ts:
                            if t not in out.setdefault(aid, {}).setdefault(h, []):
                                out[aid][h].append(t)
                if not out.get(aid):
                    out.pop(aid, None)
            if news:
                self.save()
            return out

    def pulled(self, changed):
        """Notes art that a git pull changed: {path}. New files are picked up by import_art."""
        with self.lock:
            targets = self.targets()
            folders = {(t, root): folder.resolve() for t, roots in targets.items() for root, (folder, _) in roots.items()}
            for aid, a in self.state["assets"].items():
                for t, place in list(a["places"].items()):
                    root, rel = place.split("/", 1)
                    f = folders[t, root] / rel if (t, root) in folders else None
                    if f in changed:
                        h = self.file_hash(f)
                        if h is None:   # deleted on GitHub
                            del a["places"][t]
                            a["put"].pop(t, None)
                        elif h not in (a["base"], a["put"].get(t), a.get("github", {}).get(t), self.file_hash(self.master / aid)):
                            data = read(f)
                            self.remember(aid, data)
                            self.state["incoming"].setdefault(aid, {}).setdefault(h, []).append(t)
            self.save()

    def settle(self, aid, h, take):
        """Someone else's version of an asset: take it into the master, or keep mine and write over theirs."""
        self.check(aid)
        with self.lock:
            a = self.state["assets"].get(aid)
            found = self.outside().get(aid, {})
            if not a or h not in found:
                raise Problem("That change isn't there any more")
            targets = self.targets()
            for t in found[h]:
                f = self.place(targets, t, a["places"][t]) if t in a["places"] else None
                data = read(f) if f else None
                if data is not None and blob(data, aid) == h:
                    self.remember(aid, data)
                    if take:
                        now = read(self.master / aid)
                        if now is not None:
                            self.remember(aid, now)
                        write_bytes(self.master / aid, data)
                        take = False
                    a["put"][t] = h
                    a.setdefault("github", {})[t] = h
            self.decided(aid, h)
            self.save()

    def decided(self, aid, h):
        left = self.state["incoming"].get(aid, {})
        left.pop(h, None)
        if not left:
            self.state["incoming"].pop(aid, None)

    def split(self, aid, name):
        """Undoes a "same picture, other name" link: the other name becomes its own asset."""
        with self.lock:
            a = self.state["assets"].get(aid)
            if not a or name == aid or name not in a["places"].values() or name in self.state["assets"]:
                raise Problem("Nothing to split")
            data = self.old(aid, a["base"])
            ts = [t for t, n in a["places"].items() if n == name]
            write_bytes(self.master / name, data)
            self.remember(name, data)
            self.state["assets"][name] = {"places": {t: name for t in ts}, "put": {t: a["put"].get(t) for t in ts},
                                          "base": blob(data, name)}
            for t in ts:
                del a["places"][t]
                a["put"].pop(t, None)
            self.save()

    # ---- export ---------------------------------------------------------------------------------------------
    def place(self, targets, t, place):
        root, rel = place.split("/", 1)
        return targets[t][root][0] / rel if t in targets and root in targets[t] else None

    def new_places(self, aid, targets):
        """Where a sprite the mods don't have yet belongs: every version whose folder for it exists."""
        root, rel = aid.split("/", 1)
        having = {t: r[root][0] / rel for t, r in targets.items() if root in r}
        fit = {t: aid for t, f in having.items() if f.parent.is_dir()}
        return fit or {t: aid for t in having}

    def export(self, log=print, everything=False):
        """Writes changed art to every place it goes to. Files that are already right are not written."""
        with self.lock:
            p = self.profile
            blocked = self.outside()
            if blocked:
                raise Problem("%d sprites were changed outside the manager. Choose which to keep under Changes first."
                              % len(blocked))
            targets = self.targets(p)
            changes = {c["id"] for c in self.look() if c["kind"] != "missing"}
            written = same = 0
            todo = set(self.state["assets"]) | changes
            for aid in sorted(todo):
                data = read(self.master / aid)
                if data is None:
                    continue
                if aid.endswith(".png") and not pixels.complete(data):
                    log("  skipped %s: the file is not a finished PNG" % aid)
                    continue
                a = self.state["assets"].setdefault(aid, {"places": {}, "put": {}, "base": None})
                # A file that was there and now isn't was taken out of the mod on purpose: don't bring it back.
                gone = [t for t, place in a["places"].items() if t != "folder" and a["put"].get(t)
                        and self.place(targets, t, place) and not self.place(targets, t, place).is_file()]
                for t in gone:
                    del a["places"][t], a["put"][t]
                if gone:
                    log("  %s was removed from %s; not put back" % (aid, ", ".join(gone)))
                if a["base"] and not a["places"]:
                    self.retire(aid, data, log)
                    continue
                if not a["places"]:
                    a["places"] = self.new_places(aid, targets)
                h = blob(data, aid)
                put = 0
                for t, place in a["places"].items():
                    f = self.place(targets, t, place)
                    if not f:
                        continue
                    if self.file_hash(f) != h:
                        write_bytes(f, data)
                        put += 1
                    else:
                        same += 1
                    a["put"][t] = h
                written += put
                moved = a["base"] != h
                a["base"] = h
                self.pending_new.pop(aid, None)
                if put:
                    log("  %s -> %d places" % (aid, put))
                if moved or put or everything:
                    written += self.shine(p, aid, a, data, targets, log)
            self.save()
            log("Export finished: %d files written, %d already right" % (written, same))
            return written

    def retire(self, aid, data, log):
        """An asset that no version has any more leaves the art folder. Its history stays."""
        self.remember(aid, data)
        (self.master / aid).unlink()
        del self.state["assets"][aid]
        self.state["incoming"].pop(aid, None)
        log("  %s is in no version any more: moved to the history" % aid)

    def shine(self, p, aid, a, data, targets, log):
        written = 0
        for rule in p.get("shine", []):
            if not any(fnmatch.fnmatchcase(aid, m) for m in rule["match"]):
                continue
            name = Path(aid).stem
            files = {}
            for n, png in pixels.shine(data, rule).items():
                files[rule["output"].replace("{name}", name).replace("{n}", str(n)) + ".png"] = png
                if n == 0 and rule.get("still"):
                    files[rule["still"].replace("{name}", name) + ".png"] = png
            put = 0
            for t, place in a["places"].items():
                f = self.place(targets, t, place)
                if not f or t == "folder":
                    continue
                for fname, png in files.items():
                    old = read(f.parent / fname)
                    if old is None or not pixels.same_picture(old, png):
                        write_bytes(f.parent / fname, png)
                        put += 1
            if put:
                log("  %s: shine frames made again (%d files)" % (aid, put))
            written += put
        return written

    # ---- for git --------------------------------------------------------------------------------------------
    def art_files(self, repo, texts=True, known=None):
        """Every art and lang file under a repo that an export may have written, and the hash it was given.
        known: (targets(), lang.folders()), when asking for many repos."""
        repo = Path(repo).resolve()
        targets, lang = known or (self.targets(), None)
        out = self.lang.files(repo, lang) if texts else {}
        p = self.profile
        made = self.made_patterns(p)
        inside = {}     # only the folders are looked up on disk: looking up every file takes long on Windows
        for t, roots in targets.items():
            for root, (folder, _) in roots.items():
                folder = folder.resolve()
                if folder == repo or repo in folder.parents:
                    inside[t, root] = folder
        for a in self.state["assets"].values():
            for t, place in a["places"].items():
                root, rel = place.split("/", 1)
                if (t, root) in inside:
                    out[inside[t, root] / rel] = a["put"].get(t)
        for (_, root), folder in inside.items() if made else []:
            for f in folder.rglob("*.png"):
                if any(fnmatch.fnmatchcase(root + "/" + f.relative_to(folder).as_posix(), m) for m in made):
                    out[f] = None
        return out
