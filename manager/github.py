"""Sprites here compared with the ones on GitHub: pull, see what differs, choose, push.

What GitHub has is read from git itself (the branch each version folder follows), so it doesn't matter who pushed it
or whether the pull into the folder worked. For every place a sprite goes to, the asset remembers in "github" the last
version from there that was the same as here, or that the person decided about. With that, a difference is one of:
- send:  GitHub still has that version, so the change was made here;
- newer: the sprite here is one GitHub had before, so the change was made there;
- both:  neither.
"""
import subprocess
import time
from collections import Counter

from . import pixels, release
from .art import TEXT, blob, read
from .store import Problem, quiet_flags, read_json, write_json


def out(repo, *args, stdin=None):
    r = subprocess.run(["git", "-C", str(repo)] + list(args), capture_output=True, input=stdin, **quiet_flags())
    return r.stdout if r.returncode == 0 else b""


def contents(repo, names):
    """{name: content} of several git objects (hashes, or HEAD:path) in one go."""
    data, res, i = out(repo, "cat-file", "--batch", stdin="\n".join(names).encode() + b"\n") if names else b"", {}, 0
    for name in names:
        end = data.find(b"\n", i)
        if end < 0:
            break
        line, i = data[i:end], end + 1
        if not line.endswith(b" missing"):
            size = int(line.split()[2])
            res[name] = data[i:i + size]
            i += size + 1
    return res


class Repo:
    """What one version folder's branch holds on GitHub, as of the last fetch."""

    kept = {}       # {top folder: Repo}: a commit never changes, so it is read once

    @classmethod
    def of(cls, folder):
        """The Repo of a folder, or None if it follows no branch on GitHub."""
        up = release.upstream(folder)
        if not up:
            return None
        top = release.top(folder)
        if top not in cls.kept or cls.kept[top].commit != up["commit"]:
            cls.kept[top] = cls(top, up["commit"])
        return cls.kept[top]

    def __init__(self, top, commit):
        self.top, self.commit, self.files, self.log_ = top, commit, {}, None
        for line in out(self.top, "ls-tree", "-r", "-z", "--full-tree", commit).split(b"\0"):
            if b"\t" in line:
                meta, name = line.split(b"\t", 1)
                self.files[name.decode("utf-8", "replace")] = meta.split()[2].decode()

    def past(self, name):
        """Every version of a file there has been on that branch: {hash: [when it last came in, that commit's title]}."""
        if self.log_ is None:
            self.log_, commit = {}, [0, ""]
            items = iter(out(self.top, "log", "--raw", "-z", "--no-abbrev", "--no-renames", "-m", "--first-parent",
                             "--format=%x01%ct %s", self.commit).split(b"\0"))
            for item in items:
                item = item.strip(b"\n")
                if item.startswith(b"\1"):
                    when, _, title = item[1:].partition(b" ")
                    commit = [int(when), title.decode("utf-8", "replace").replace("[skip ci]", "").strip()]
                elif item.startswith(b":"):
                    p, path = item.split(), next(items).decode("utf-8", "replace")
                    self.log_.setdefault(path, {}).setdefault(p[3].decode(), commit)     # the newest commit comes first
        return self.log_.get(name, {})

    def read(self, hashes):
        return contents(self.top, sorted(hashes))


class Github:
    def __init__(self, art):
        self.art, self.file = art, art.dir / "github.json"
        self.now = read_json(self.file) or {"when": None, "files": {}, "past": {}, "missing": [], "arrived": []}

    # ---- looking --------------------------------------------------------------------------------------------
    def refresh(self):
        """Reads what the last fetch brought. Doesn't use the network, and changes no sprite."""
        art = self.art
        with art.lock:
            if not art.state["imported"]:
                return
            targets, repos, missing = art.targets(), [], []
            work = release.work_folders(art)
            for (label, _), repo in zip(work, release.each(work, lambda w: Repo.of(w[1]))):
                if repo:
                    repos.append(repo)
                else:
                    missing.append(label)
            where = {}      # (target, root) -> (repo, path of the root in it)
            for t, roots in targets.items():
                for root, (folder, _) in roots.items():
                    f = folder.resolve()
                    repo = next((r for r in repos if t != "folder" and (r.top == f or r.top in f.parents)), None)
                    if repo:
                        rel = f.relative_to(repo.top).as_posix()
                        where[t, root] = (repo, "" if rel == "." else rel + "/")
            files, past, differ, asked, same, made = {}, {}, [], {}, {}, {}
            for aid, a in art.state["assets"].items():
                mine, agreed = art.file_hash(art.master / aid), a.setdefault("github", {})
                for t, place in a["places"].items():
                    root, rel = place.split("/", 1)
                    if (t, root) not in where:
                        continue
                    repo, base = where[t, root]
                    raw = repo.files.get(base + rel)
                    files.setdefault(t, {})[place] = raw
                    if raw and raw == mine:
                        agreed[t] = raw
                    elif raw and mine:
                        log = repo.past(base + rel)
                        old = {h: log[h] for h in log if h not in (raw, "0" * 40)}
                        if raw in log:
                            made.setdefault(aid, {})[raw[:12]] = log[raw]
                        differ.append((aid, a, t, place, repo, raw, mine, old))
                        asked.setdefault(repo, set()).update([raw] + ([] if agreed.get(t) == raw or mine in old else list(old)))
            blobs = {}
            for repo, hashes in asked.items():
                blobs.update(repo.read(h for h in hashes if h not in blobs))

            def alike(aid, mine, h):
                """The same picture saved by another program is no difference."""
                if (mine, h) not in same:
                    same[mine, h] = aid.endswith(".png") and h in blobs and \
                        pixels.same_picture(read(art.master / aid) or b"", blobs[h])
                return same[mine, h]
            for aid, a, t, place, repo, raw, mine, old in differ:
                data, agreed = blobs.get(raw, b""), a["github"]
                h = blob(data, aid) if aid.lower().endswith(TEXT) else raw
                if h == mine or alike(aid, mine, raw):
                    files[t][place] = agreed[t] = mine
                    continue
                files[t][place] = h
                if h != raw and raw[:12] in made.get(aid, {}):
                    made[aid][h[:12]] = made[aid][raw[:12]]
                if agreed.get(t) != h and mine not in old:
                    twin = next((o for o in old if alike(aid, mine, o)), None)
                    if twin:
                        old = dict(old, **{mine: old[twin]})
                if mine in old:
                    made.setdefault(aid, {})[mine[:12]] = old[mine]
                elif "folder" in a["places"]:       # the hand-made folder knows when the picture was really drawn
                    f = art.place(targets, "folder", a["places"]["folder"])
                    if f and art.file_hash(f) == mine:
                        made.setdefault(aid, {})[mine[:12]] = [int(f.stat().st_mtime), ""]
                if t not in agreed and h not in art.state["incoming"].get(aid, {}):
                    # The first look: a version that was here before needs no question.
                    if h in (a["put"].get(t), a["base"]) or mine not in old and art.has(aid, h):
                        agreed[t] = h
                agreed.setdefault(t, "")        # looked at, and not decided yet
                past.setdefault(t, {})[place] = sorted(old)
            for aid, _, _, _, _, raw, _, _ in differ:   # kept in the history, so both can be shown and either restored
                if raw in blobs and not alike(aid, art.file_hash(art.master / aid), raw):
                    art.remember(aid, blobs[raw])
            self.now.update(files=files, past=past, missing=missing, made=made)
            self.save()
            art.save()

    def save(self):
        write_json(self.file, self.now)

    def modified(self, aid, h, file=None):
        """When a version was made, in seconds, and the title of the commit it came with. A file's own date can be later
        than that (it may have been copied), so the earlier one counts."""
        when, title = self.now.get("made", {}).get(aid, {}).get((h or "")[:12], [None, ""])
        try:
            own = int(file.stat().st_mtime) if file else None
        except OSError:
            own = None
        return min((x for x in (when, own) if x), default=None), title

    def view(self, listing):
        """{"when", "missing", "arrived", "rows": [{id, kind, hash, mine, targets, mine_date, date, title}]} for the page."""
        art, files, rows = self.art, self.now["files"], []
        with art.lock:
            for item in listing if self.now["when"] else []:
                aid, a = item["id"], art.state["assets"].get(item["id"])
                if a is None:
                    rows.append({"id": aid, "kind": "send", "hash": None, "mine": item["hash"], "targets": []})
                    continue
                mine, agreed, theirs, send = art.file_hash(art.master / aid), a.get("github", {}), {}, []
                if not mine:
                    continue
                for t, place in a["places"].items():
                    if t not in files:
                        continue
                    h = files[t].get(place)
                    if h == mine or not h and agreed.get(t):     # taken out on GitHub: the pull deals with it
                        continue
                    if not h or agreed.get(t) == h:
                        send.append((t, h))
                    else:
                        kind = "newer" if mine in self.now["past"].get(t, {}).get(place, []) else "both"
                        theirs.setdefault(h, {})[t] = kind
                for h, ts in theirs.items():
                    rows.append({"id": aid, "kind": "both" if "both" in ts.values() else "newer", "hash": h[:12],
                                 "mine": mine[:12], "targets": list(ts)})
                if send and not theirs:
                    h = Counter(h for _, h in send).most_common(1)[0][0]
                    rows.append({"id": aid, "kind": "send", "hash": h and h[:12], "mine": mine[:12], "targets": [t for t, _ in send]})
            for r in rows:
                r["mine_date"] = self.modified(r["id"], r["mine"], art.master / r["id"])[0]
                r["date"], r["title"] = self.modified(r["id"], r["hash"])
            have = {i["id"] for i in listing}
            return {"when": self.now["when"], "missing": self.now["missing"], "rows": rows,
                    "arrived": [i for i in self.now["arrived"] if i in have]}

    def undecided(self):
        return [r for r in self.view(self.art.listing())["rows"] if r["kind"] != "send"]

    # ---- choosing -------------------------------------------------------------------------------------------
    def settle(self, aid, h, take):
        """GitHub's version of a sprite: take it, or keep the one here (which then counts as the newer one)."""
        art = self.art
        art.check(aid)
        with art.lock:
            a = art.state["assets"].get(aid)
            if not a or len(h or "") < 12:
                raise Problem("That sprite isn't there any more")
            targets, found = art.targets(), None
            for t, place in a["places"].items():
                there = self.now["files"].get(t, {}).get(place)
                if there and there.startswith(h):
                    found = there
                    a.setdefault("github", {})[t] = there
                    f = art.place(targets, t, place)
                    if f and art.file_hash(f) == there:
                        a["put"][t] = there
            if not found:
                raise Problem("GitHub has another version by now. Pull again.")
            if take:
                art.restore(aid, found)
            art.decided(aid, found)
            art.save()

    def settle_all(self, kind, take):
        for r in self.undecided():
            if r["kind"] == kind:
                self.settle(r["id"], r["hash"], take)

    # ---- pull and push --------------------------------------------------------------------------------------
    def pull(self, job, versions=None, get_new=False):
        """Gets the newest of every version, then compares. Compares also if some version couldn't be updated."""
        art = self.art
        before = set(art.state["assets"])
        self.refresh()
        try:
            release.update(art, job, versions, get_new)
        finally:
            if art.state["imported"]:
                self.now.update(when=time.strftime("%Y-%m-%d %H:%M"), arrived=sorted(set(art.state["assets"]) - before))
                self.refresh()
                self.report(job)

    def report(self, job):
        n = Counter(r["kind"] for r in self.view(self.art.listing())["rows"])
        job.log("Sprites: %d new, %d newer on GitHub, %d changed in both places, %d not on GitHub yet" %
                (len(self.now["arrived"]), n["newer"], n["both"], n["send"]))

    def push(self, job, message):
        """Puts the sprites from here into every version and sends only those, no code."""
        self.pull(job)
        left = self.undecided()
        if left:
            raise Problem("GitHub has other versions of %d sprites. Choose which to keep first, then push again." % len(left))
        self.art.export(job.log)
        try:
            release.commit(self.art, job, message or "Update textures", sprites_only=True)
        finally:
            self.refresh()
