"""The texts of a mod (assets/<id>/lang/*.json), edited once for every version and loader.

Unlike art, these files are never copied over each other: versions don't all have the same entries. The master
lang/<id>/en_us.json holds every entry any version has. A text that is different in some version is kept in
lang/only-<version>/..., and state remembers which entries only some versions have. export() then changes only the
lines that differ, so each file keeps its own order, spacing and extra entries.

Three ways of writing the same thing are used here:
- a table: {target: {key: text}}, what each file says;
- a pack: {"main": {key: text}, "over": {scope: {key: text}}, "part": {key: [targets]}}, the same without repeats;
- the master files, which are the "main" and "over" of the pack that the person edits.
"""
import json
import re
import subprocess
import time
from collections import Counter
from json.decoder import scanstring
from pathlib import Path

from . import layout
from .store import Problem, quiet_flags, read_json, write_bytes, write_json

BOM = b"\xef\xbb\xbf"
RAW = "\0"          # marks an entry that isn't plain text (a list, say): kept as it is written in the file
SPACE = " \t\r\n"


# ---- one file ----------------------------------------------------------------------------------------------------
def scan(text):
    """The entries of a lang file with everything around them, so it can be put back together exactly.

    Returns (head, [[lead, key, between, value, after]], tail). value is the text, or RAW and the JSON as written.
    """
    def fail(i, why):
        raise ValueError("line %d: %s" % (text.count("\n", 0, i) + 1, why))

    def skip(i):
        while i < len(text) and text[i] in SPACE:
            i += 1
        return i
    i = skip(0)
    if text[i:i + 1] != "{":
        fail(i, "it should start with {")
    head, mark, items = text[:i + 1], i + 1, []
    i = skip(mark)
    if text[i:i + 1] == "}":
        return head, items, text[mark:]
    while True:
        if text[i:i + 1] != '"':
            fail(i, "expected a name in quotes" + (" (is there a comma too many?)" if text[i:i + 1] == "}" else ""))
        lead = text[mark:i]
        try:
            key, j = scanstring(text, i + 1, False)
        except ValueError:
            fail(i, "a quote is missing")
        k = skip(j)
        if text[k:k + 1] != ":":
            fail(k, "expected : after %s" % json.dumps(key))
        k = skip(k + 1)
        between = text[j:k]
        try:
            value, end = json.JSONDecoder(strict=False).raw_decode(text, k)
        except ValueError:
            fail(k, "the text of %s can't be read" % json.dumps(key))
        if not isinstance(value, str):
            value = RAW + text[k:end]
        n = skip(end)
        items.append([lead, key, between, value, text[end:n]])
        if text[n:n + 1] == ",":
            mark, i = n + 1, skip(n + 1)
        elif text[n:n + 1] == "}":
            tail = items[-1][4] + text[n:]
            items[-1][4] = ""
            return head, items, tail
        else:
            fail(n, "expected a comma after %s" % json.dumps(key))


def entries(data):
    """{key: text} of a file's bytes."""
    return {i[1]: i[3] for i in scan(data.decode("utf-8-sig"))[1]}


def change(data, want):
    """The same file with exactly the entries of want. Lines that are already right are left as they are."""
    bom, text = data.startswith(BOM), data.decode("utf-8-sig")
    head, items, tail = scan(text)
    ascii_only = "\\u" in text and all(ord(c) < 128 for c in text)

    def quoted(v):
        return v[1:] if v.startswith(RAW) else json.dumps(v, ensure_ascii=ascii_only)
    eol = "\r\n" if "\r\n" in text else "\n"
    leads = Counter(i[0] for i in items)
    lead = leads.most_common(1)[0][0] if items else eol + "  "
    between = items[0][2] if items else ": "
    if not items and "\n" not in tail:
        tail = eol + tail.lstrip()
    # The text of an entry that stays is taken from the file itself, so its own way of escaping stays too.
    raw = {}
    pos = len(head)
    for it in items:
        start = pos + len(it[0]) + len(text[pos + len(it[0]):scanstring(text, pos + len(it[0]) + 1, False)[1]]) + len(it[2])
        end = json.JSONDecoder(strict=False).raw_decode(text, start)[1]
        raw[id(it)] = (text[pos + len(it[0]):start - len(it[2])], text[start:end])
        pos = end + len(it[4]) + 1
    out = []
    for n, it in enumerate(items):
        if it[1] in want:
            name, value = raw[id(it)]
            out.append([it[0], it[1], name + it[2] + (value if want[it[1]] == it[3] else quoted(want[it[1]])) + it[4]])
        elif it[0].count("\n") > 1 and n + 1 < len(items) and items[n + 1][0].count("\n") == 1:
            items[n + 1][0] = it[0]   # keep the empty line that set the group apart
    there = {o[1] for o in out}
    before = None
    for k, v in want.items():
        if k not in there:
            at = next((n + 1 for n in range(len(out) - 1, -1, -1) if out[n][1] == before), 0 if before is None else len(out))
            out.insert(at, [lead, k, json.dumps(k, ensure_ascii=ascii_only) + between + quoted(v)])
        before = k
    new = head + ",".join(o[0] + o[2] for o in out) + (tail if out else eol + "}" + eol)
    made = (BOM if bom else b"") + new.encode("utf-8")
    if entries(made) != want:
        raise Problem("A lang file could not be changed safely, so it was left alone.")
    return made


# ---- many files --------------------------------------------------------------------------------------------------
def scopes(target):
    """The names of the folders that can hold a target's own texts, most exact first."""
    exact = target.replace("/", "-").rstrip("-.")
    return [exact] if target.startswith("extra/") else [exact, target.split("/")[0]]


def pack(table, old=()):
    """A table without its repeats. The most common text is the main one; if two tie, the newest version's."""
    targets = list(table)
    order = list(old)
    for t in reversed(targets):     # newest first; entries of older versions come after the one they follow there
        before, known = None, set(order)
        for k in table[t]:
            if k not in known:
                order.insert(order.index(before) + 1 if before in known else len(order) if not before else 0, k)
                known.add(k)
            before = k
    out = {"main": {}, "over": {}, "part": {}}
    for k in order:
        has = {t: table[t][k] for t in targets if k in table[t]}
        if not has:
            continue
        count = Counter(has.values())
        main = max(has, key=lambda t: (count[has[t]], targets.index(t)))
        out["main"][k] = has[main]
        if len(has) < len(targets):
            out["part"][k] = list(has)
        for t, text in has.items():
            if text != has[main]:
                same = {has.get(o) for o in targets if o.split("/")[0] == t.split("/")[0] and o in has}
                out["over"].setdefault(scopes(t)[-1 if len(same) == 1 else 0], {})[k] = text
    return out


def unpack(p, target):
    """{key: text} of one target."""
    out = {}
    own = [p["over"].get(s, {}) for s in scopes(target)]
    for k, text in p["main"].items():
        if k in p["part"] and target not in p["part"][k]:
            continue
        out[k] = next((o[k] for o in own if k in o), text)
    return out


class Lang:
    def __init__(self, art):
        self.art = art
        self.master = art.dir / "lang"
        self.file = art.dir / "lang.json"
        self.state = read_json(self.file) or {}
        self.seen = {}

    def save(self):
        write_json(self.file, self.state)

    # ---- where the files are --------------------------------------------------------------------------------
    def folders(self):
        """{target: {mod id: folder}}, oldest version first, extra branches before them."""
        p, out = self.art.profile, {}
        for b in p.get("extra_branches", []):
            clone = self.art.dir / "branches" / b["branch"]
            for d in sorted(clone.rglob("lang")) if clone.is_dir() else []:
                if d.is_dir() and d.parent.parent.name == "assets":
                    where = d.parent.parent.parent.relative_to(clone).as_posix()
                    out.setdefault("extra/%s/%s" % (b["branch"], where), {})[d.parent.name] = d
        for ver, repo in layout.repos(p["path"]):
            for m in layout.modules(repo):
                found = {d.parent.name: d for d in sorted((repo / m / layout.RES / "assets").glob("*/lang")) if d.is_dir()}
                if found:
                    out["%s/%s" % (ver, m)] = found
        return out

    def parse(self, path):
        """(entries, hash) of a file, remembered by size and time. None if it isn't there."""
        from .art import blob, read
        try:
            s = path.stat()
        except OSError:
            return None
        sig = (s.st_size, s.st_mtime_ns)
        if self.seen.get(str(path), (None,))[0] != sig:
            data = read(path)
            if data is None:
                return None
            try:
                self.seen[str(path)] = (sig, (entries(data), blob(data, path.name)))
            except ValueError as e:     # also text that isn't UTF-8
                raise Problem("%s can't be read. %s" % (path, e))
        return self.seen[str(path)][1]

    def mine(self, fid):
        """The pack the person is editing: the master files."""
        s = self.state[fid]
        main = self.parse(self.master / fid)
        if main is None:
            raise Problem("%s is gone from the lang folder. Restore it from its history." % fid)
        out = {"main": main[0], "over": {}, "part": dict(s["part"])}
        for d in sorted(self.master.glob("only-*")):
            own = self.parse(d / fid)
            if own:
                out["over"][d.name[5:]] = own[0]
        english = self.english(fid)
        for k in main[0]:
            if k not in s["base"]["main"] and k not in out["part"] and english:
                has = english["part"].get(k)    # a new translation goes where the English entry is
                if has:
                    out["part"][k] = [t for t in s["targets"] if t in has]
        return out

    def english(self, fid):
        """The pack of the same mod id's en_us file, for other languages."""
        other = fid.split("/")[0] + "/en_us.json"
        return self.mine(other) if other != fid and other in self.state else None

    def table(self, fid, p=None):
        p = p or self.mine(fid)
        return {t: unpack(p, t) for t in self.state[fid]["targets"]}

    def write(self, fid, p):
        """Puts a pack into the master files."""
        def put(path, texts):
            old = path.read_bytes() if path.is_file() else b"{}\n"
            write_bytes(path, change(old, texts))
        put(self.master / fid, p["main"])
        for d in list(self.master.glob("only-*")):
            if d.name[5:] not in p["over"] and (d / fid).is_file():
                (d / fid).unlink()
        for scope, texts in p["over"].items():
            put(self.master / ("only-" + scope) / fid, texts)
        self.state[fid]["part"] = p["part"]

    # ---- keeping up with the mod's own files ----------------------------------------------------------------
    def committed(self, path, commit):
        """The entries of a file in a commit, or None."""
        if not commit:
            return None
        r = subprocess.run(["git", "-C", str(path.parent), "show", "%s:./%s" % (commit, path.name)], capture_output=True,
                           **quiet_flags())
        try:
            return entries(r.stdout) if r.returncode == 0 else None
        except ValueError:
            return None

    def head(self, folder, cache):
        if folder not in cache:
            from .release import head
            cache[folder] = head(folder)
        return cache[folder]

    def sync(self, log=print):
        """Takes in what changed in the mod's own files. Only where the person changed the same text is it a question."""
        with self.art.lock:
            folders, heads = self.folders(), {}
            files = {}
            for t, ids in folders.items():
                for ns, d in ids.items():
                    for f in sorted(d.glob("*.json")):
                        files.setdefault("%s/%s" % (ns, f.name), {})[t] = f
            taken = asked = 0
            for fid, places in sorted(files.items(), key=lambda x: (not x[0].endswith("/en_us.json"), x[0])):
                actual = {t: self.parse(f) for t, f in places.items()}
                s = self.state.get(fid)
                if s is None:
                    p = pack({t: a[0] for t, a in actual.items()})
                    self.state[fid] = {"targets": list(places), "part": p["part"], "base": p, "conflicts": [],
                                       "put": {t: a[1] for t, a in actual.items()},
                                       "heads": {t: self.head(f.parent, heads) for t, f in places.items()}}
                    self.write(fid, p)
                    self.remember(fid)
                    log("  %s: %d texts from %d files" % (fid, len(p["main"]), len(places)))
                    continue
                base = {t: unpack(s["base"], t) for t in s["targets"]}
                mine = self.table(fid)
                new, changed = [], False
                for t, f in places.items():
                    texts, h = actual[t]
                    now = self.head(f.parent, heads)
                    if t in base and h == s["put"].get(t):
                        s["heads"][t] = now
                        continue
                    changed = True
                    if t not in base:                                  # a new version, or this language is new there
                        p = self.mine(fid)
                        pending = {k for k in p["main"] if p["main"][k] != s["base"]["main"].get(k)}
                        mine[t] = {k: p["main"][k] if k in pending else v for k, v in texts.items()}
                        new.append(t)
                    else:
                        was = base[t]
                        if texts == self.committed(f, now):            # git wrote it
                            then = s["heads"].get(t)
                            was = texts if then == now else self.committed(f, then) or was
                        for k in list(dict.fromkeys(list(was) + list(texts))):
                            theirs, own = texts.get(k), mine[t].get(k)
                            if theirs == was.get(k) or theirs == own:
                                continue
                            if own == was.get(k):
                                taken += 1
                                if theirs is None:
                                    mine[t].pop(k, None)
                                else:
                                    mine[t] = placed(mine[t], k, theirs, texts)
                            else:
                                asked += 1
                                self.ask(s, k, theirs, t)
                    base[t] = texts
                    s["put"][t], s["heads"][t] = h, now
                gone = [t for t in base if t not in places and t in s["put"]]
                for t in gone:                                         # taken out of the mod on purpose
                    changed = True
                    base.pop(t), mine.pop(t, None), s["put"].pop(t, None), s["heads"].pop(t, None)
                if changed:
                    keep = [t for t in folders if t in places or t in mine and t not in gone]
                    s["targets"] = keep
                    s["base"] = pack({t: base[t] for t in keep if t in base}, s["base"]["main"])
                    self.write(fid, pack({t: mine[t] for t in keep}, self.mine(fid)["main"]))
            for fid in [f for f in self.state if f not in files and self.state[f]["put"]]:
                self.remember(fid)
                for d in [self.master] + list(self.master.glob("only-*")):
                    if (d / fid).is_file():
                        (d / fid).unlink()
                del self.state[fid]
                log("  %s is in no version any more: moved to the history" % fid)
            for s in self.state.values():
                s["conflicts"] = [c for c in s["conflicts"] if c["targets"]]
            self.save()
            if taken:
                log("Texts changed in the mod's own files and taken in: %d" % taken)
            if asked:
                log("Texts changed both here and in the mod's own files: %d. Choose under Changes." % asked)

    def ask(self, s, key, text, target):
        for c in s["conflicts"]:
            if c["key"] == key:
                c["targets"] = [t for t in c["targets"] if t != target]
        for c in s["conflicts"]:
            if c["key"] == key and c["text"] == text:
                c["targets"].append(target)
                return
        s["conflicts"].append({"key": key, "text": text, "targets": [target]})

    def settle(self, fid, key, text, take):
        with self.art.lock:
            s = self.known(fid)
            c = next((c for c in s["conflicts"] if c["key"] == key and c["text"] == text), None)
            if not c:
                raise Problem("That change isn't there any more")
            if take:
                self.put(fid, {t: text for t in c["targets"] if t in s["targets"]}, key)
            s["conflicts"].remove(c)
            self.save()

    # ---- editing --------------------------------------------------------------------------------------------
    def known(self, fid):
        if fid not in self.state:
            raise Problem("There is no lang file %s" % fid)
        return self.state[fid]

    def put(self, fid, texts, key):
        """Sets one entry per target: {target: text or None}."""
        table = self.table(fid)
        for t, text in texts.items():
            if text is None:
                table[t].pop(key, None)
            else:
                table[t] = placed(table[t], key, text, self.mine(fid)["main"])
        self.write(fid, pack(table, self.mine(fid)["main"]))

    def set(self, fid, key, text, scope=None, after=None):
        """One text, typed once. With a scope: only that version's own text. An empty text removes the entry."""
        with self.art.lock:
            s = self.known(fid)
            key = key.strip()
            if not key or RAW in key or RAW in (text or ""):
                raise Problem("An entry needs a name")
            p = self.mine(fid)
            if scope:
                if scope not in p["over"] or key not in p["over"][scope]:
                    raise Problem("That version has no text of its own here")
                p["over"][scope][key] = text
            elif not text:
                p["main"].pop(key, None)
                p["part"].pop(key, None)
                for o in p["over"].values():
                    o.pop(key, None)
            elif key in p["main"]:
                p["main"][key] = text
            else:
                p["main"] = placed(p["main"], key, text, None, after)
                english = self.english(fid)
                has = english["part"].get(key) if english else None
                if has:
                    p["part"][key] = [t for t in s["targets"] if t in has]
            p["over"] = {k: v for k, v in p["over"].items() if v}
            self.write(fid, p)
            self.save()

    def remove(self, ns, key):
        """Takes an entry out of every language."""
        with self.art.lock:
            for fid in self.state:
                if fid.startswith(ns + "/") and key in self.mine(fid)["main"]:
                    self.set(fid, key, None)

    def everywhere(self, fid, key, fill):
        """The main text in every version that has the entry. With fill: also in those that don't."""
        with self.art.lock:
            s, p = self.known(fid), self.mine(fid)
            if key in p["main"]:
                now = self.table(fid, p)
                self.put(fid, {t: p["main"][key] for t in s["targets"] if fill or key in now[t]}, key)
                self.save()

    def back(self, fid, key):
        """An entry as it was at the last export."""
        with self.art.lock:
            s = self.known(fid)
            self.put(fid, {t: unpack(s["base"], t).get(key) for t in s["targets"]}, key)
            self.save()

    def add(self, ns, code):
        """A new language, in every version that has English."""
        with self.art.lock:
            code = code.strip().lower().replace("-", "_")
            if not re.match(r"^[a-z]{2,4}(_[a-z0-9]{2,8})?$", code):
                raise Problem("A language is written like pt_br or en_us")
            fid, english = "%s/%s.json" % (ns, code), "%s/en_us.json" % ns
            if fid in self.state:
                raise Problem("That language is already here")
            targets = self.known(english)["targets"]
            self.state[fid] = {"targets": list(targets), "part": {}, "conflicts": [], "put": {}, "heads": {},
                               "base": {"main": {}, "over": {}, "part": {}}}
            write_bytes(self.master / fid, b"{\n}\n")
            self.save()

    # ---- history --------------------------------------------------------------------------------------------
    def remember(self, fid):
        """Keeps the master file as it is now, once."""
        from .art import read
        data = read(self.master / fid)
        if data is not None:
            self.art.remember("lang/" + fid, data)

    def restore(self, fid, h):
        with self.art.lock:
            self.known(fid)
            data = self.art.old("lang/" + fid, h)
            entries(data)
            self.remember(fid)
            write_bytes(self.master / fid, data)

    # ---- export and changes ---------------------------------------------------------------------------------
    def changes(self, fid):
        """[{key, before, after, note}] of what isn't exported yet."""
        s, p = self.known(fid), self.mine(fid)
        now, was, out = self.table(fid, p), {t: unpack(s["base"], t) for t in s["targets"]}, []
        for k in dict.fromkeys(list(p["main"]) + list(s["base"]["main"])):
            differ = [t for t in s["targets"] if now[t].get(k) != was[t].get(k)]
            if differ:
                out.append({"key": k, "before": was[differ[-1]].get(k), "after": now[differ[-1]].get(k), "places": len(differ)})
        return out

    def export(self, log=print):
        """Changes the lines that differ in every version. Everything else in the files stays as it is."""
        from .art import blob, read
        with self.art.lock:
            self.sync(log)
            asked = sum(len(s["conflicts"]) for s in self.state.values())
            if asked:
                raise Problem("Texts changed both here and in the mod's own files: %d. Choose which to keep under "
                              "Changes first." % asked)
            folders, heads, written = self.folders(), {}, 0
            for fid, s in self.state.items():
                ns, name = fid.split("/")
                p, put, lines = self.mine(fid), 0, set()
                for t in s["targets"]:
                    want = unpack(p, t)
                    if ns not in folders.get(t, {}):
                        continue
                    f = folders[t][ns] / name
                    data = read(f)
                    if data is None and not want:
                        continue
                    old = entries(data) if data is not None else {}
                    if old != want:
                        lines |= {k for k in list(old) + list(want) if old.get(k) != want.get(k)}
                        data = change(data if data is not None else b"{\n}\n", want)
                        write_bytes(f, data)
                        put += 1
                    s["put"][t], s["heads"][t] = blob(data, name), self.head(f.parent, heads)
                if put:
                    log("  lang/%s: %d changed, written to %d places" % (fid, len(lines), put))
                    self.remember(fid)
                    s["base"] = pack(self.table(fid, p), p["main"])
                    s["part"] = dict(s["base"]["part"])
                written += put
            self.save()
            log("Texts finished: %d files written" % written)
            return written

    def files(self, repo, known=None):
        """Every lang file under a repo that export() may have written, and the hash it was given."""
        out = {}
        folders = {}
        for t, ids in ((known if known is not None else self.folders()) if self.state else {}).items():
            for ns, d in ids.items():
                d = d.resolve()
                if repo in d.parents:
                    folders[t, ns] = d
        for fid, s in self.state.items():
            ns, name = fid.split("/")
            for t, h in s["put"].items():
                if (t, ns) in folders:
                    out[folders[t, ns] / name] = h
        return out

    # ---- for the page ---------------------------------------------------------------------------------------
    def stamp(self):
        """Changes whenever a master file does, or what is exported. And how many texts wait for an export."""
        if not self.state:
            return {"stamp": "", "changes": 0}
        with self.art.lock:
            n = 0
            for fid in self.state:
                try:
                    n += len(self.changes(fid))
                except Problem:
                    pass
            times = sorted((str(f), f.stat().st_mtime_ns) for f in self.master.rglob("*.json"))
            return {"stamp": "%x" % (hash((tuple(times), self.file.stat().st_mtime_ns)) & 0xffffffffffff), "changes": n}

    def view(self):
        """Everything the Languages page shows."""
        with self.art.lock:
            out = {}
            for fid in sorted(self.state, key=lambda f: (not f.endswith("/en_us.json"), f)):
                ns, name = fid.split("/")
                s = self.state[fid]
                g = out.setdefault(ns, {"id": ns, "langs": [], "rows": {}, "targets": s["targets"]})
                row = {"file": fid, "code": name[:-5], "places": len(s["targets"]), "error": None}
                g["langs"].append(row)
                try:
                    p, changes = self.mine(fid), {c["key"]: c for c in self.changes(fid)}
                except Problem as e:
                    row["error"] = str(e)
                    continue
                for k in dict.fromkeys(list(p["main"]) + list(changes)):
                    r = g["rows"].setdefault(k, {"key": k, "text": {}, "over": {}, "changed": {}, "where": None})
                    r["text"][row["code"]] = p["main"].get(k)
                    own = {sc: o[k] for sc, o in p["over"].items() if k in o}
                    if own:
                        r["over"][row["code"]] = own
                    if k in changes:
                        r["changed"][row["code"]] = changes[k]["before"]
                    if k in p["part"] and (r["where"] is None or row["code"] == "en_us"):
                        r["where"] = p["part"][k]
            conflicts = [dict(c, file=f, mine=self.parse(self.master / f)[0].get(c["key"]))
                         for f, s in self.state.items() for c in s["conflicts"]]
            return dict(self.stamp(), groups=[dict(g, rows=list(g["rows"].values())) for g in out.values()],
                        conflicts=conflicts)


def placed(texts, key, text, like, after=None):
    """texts with one entry set; a new one goes after the entry it follows in like (or after the named one)."""
    if key in texts:
        return {k: text if k == key else v for k, v in texts.items()}
    if like and key in like:
        order = list(like)
        after = next((k for k in reversed(order[:order.index(key)]) if k in texts), None)
        if after is None:
            return {key: text, **texts}
    if after not in texts:
        return {**texts, key: text}
    out = {}
    for k, v in texts.items():
        out[k] = v
        if k == after:
            out[key] = text
    return out
