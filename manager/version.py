"""The mod's own version number: mod_version in the gradle.properties of every Minecraft version and loader.

Extra branches that the version branches are generated from may keep it in a .json at their top instead.
"""
import re
from pathlib import Path

from . import layout
from .store import Problem, write_bytes

LINE = {".properties": re.compile(rb"(?m)^([ \t]*mod_version[ \t]*[=:][ \t]*)([^\s#]+)"),
        ".json": re.compile(rb'("mod_version"\s*:\s*")([^"]+)')}


def key(number):
    """For comparing: 1.10 is newer than 1.9, and 1.2 is the same as 1.2.0."""
    p = [int(x) for x in re.match(r"[0-9.]*", number).group(0).split(".") if x]
    while p and p[-1] == 0:
        p.pop()
    return tuple(p)


def read_number(data, name):
    line = LINE.get(Path(name).suffix)
    m = line.search(data) if line and data else None
    return m.group(2).decode("utf-8", "replace") if m else None


def with_number(data, name, number):
    return LINE[Path(name).suffix].sub(lambda m: m.group(1) + number.encode(), data, count=1)


def places(art, versions=None):
    """[(target, file)] of every file that holds the number, oldest Minecraft version first."""
    from .art import read
    p, out = art.profile, []

    def add(target, f):
        if read_number(read(f), f.name):
            out.append((target, f))
    for b in p.get("extra_branches", []):
        clone = art.dir / "branches" / b["branch"]
        for f in sorted(clone.glob("*")) if clone.is_dir() else []:
            if f.suffix in LINE:
                add("extra/" + b["branch"], f)
    for v, repo in layout.repos(p["path"]):
        if versions and v not in versions:
            continue
        projects = layout.loader_projects(repo)
        if repo not in [d for _, d in projects]:
            add(v + "/shared", repo / "gradle.properties")
        for l, d in projects:
            add("%s/%s" % (v, l), d / "gradle.properties")
    return out


KNOWN = {}      # (file, commit) -> number


def committed(files):
    """{file: its number in the last commit, or as it is if it isn't in git}"""
    from .art import read
    from .github import contents
    from .release import each, head, root
    at = {f: (str(f), head(f.parent)) for f in files}
    ask = {}
    for f in files:
        if at[f][1] and at[f] not in KNOWN:
            ask.setdefault(root(f.parent), []).append(f)

    def look(item):
        base, fs = item
        names = {f: "HEAD:" + f.resolve().relative_to(base).as_posix() for f in fs}
        found = contents(base, list(names.values()))
        for f, name in names.items():
            KNOWN[at[f]] = read_number(found.get(name), f.name)
    each(ask.items(), look)
    return {f: KNOWN[at[f]] if at[f][1] else read_number(read(f), f.name) for f in files}


def following(number):
    """The next numbers after this one, written as long as it is: 1.7 is followed by 1.7.1, 1.8 or 2.0."""
    parts = [int(x) for x in re.match(r"[0-9.]*", number).group(0).split(".") if x] or [0]
    size = max(len(parts), 2)
    a = (parts + [0, 0, 0])[:3]
    short = lambda p: ".".join(str(x) for x in p[:min(size, 3)])
    return {"fix": "%d.%d.%d" % (a[0], a[1], a[2] + 1), "addition": short([a[0], a[1] + 1, 0]), "big": short([a[0] + 1, 0, 0])}


def view(art):
    """The numbers as they are, and what could come next. Counts on from the last commit, so that running the step
    again after a failed build doesn't skip a number."""
    from .art import read
    found = places(art)
    if not found:
        return {"places": [], "next": None, "highest": None}
    old = committed([f for _, f in found])
    rows = [{"target": t, "number": read_number(read(f), f.name), "committed": old[f]} for t, f in found]
    highest = max((r["committed"] or r["number"] for r in rows), key=key)
    return {"places": rows, "next": following(highest), "highest": highest}


def put(art, number, versions=None, log=print):
    """Sets the number. Only that line changes in each file."""
    from .art import read
    number = (number or "").strip()
    if not re.match(r"^\d+(\.\d+)+[0-9A-Za-z.+]*$", number):
        raise Problem("A version number looks like 1.4.2 (no spaces or dashes: the jar names are read by them)")
    found = places(art, versions)
    if not found:
        raise Problem("No mod_version found in this mod's gradle.properties files")
    old = committed([f for _, f in found])
    for t, f in found:
        if old[f] and key(old[f]) > key(number):
            raise Problem("%s is already at %s, which is newer than %s." % (t, old[f], number))
    done = {}
    for t, f in found:
        data = read(f)
        now = read_number(data, f.name)
        if now != number:
            write_bytes(f, with_number(data, f.name, number))
            done.setdefault(now, []).append(t)
    for now, ts in done.items():
        log("  %s -> %s: %s" % (now, number, ", ".join(ts)))
    log("Version %s: %d files changed, %d already right" % (number, sum(map(len, done.values())), len(found) - sum(map(len, done.values()))))


def set_aside(base, coming):
    """Before a pull: puts back files it changes in which only the number is different here. {file: my number}"""
    from .art import read
    from .release import git, status
    out = {}
    for st, name in status(base):
        f = (base / name).resolve()
        if f not in coming or f.suffix not in LINE or st == "??":
            continue
        data = (read(f) or b"").replace(b"\r\n", b"\n")
        mine = read_number(data, name)
        theirs = git(base, "show", "HEAD:" + name, check=False).encode()
        if mine and read_number(theirs, name) and with_number(theirs, name, mine).replace(b"\r\n", b"\n") == data:
            git(base, "checkout", "HEAD", "--", name)
            out[f] = mine
    return out


def put_back(aside):
    """After the pull: my number again, unless a newer one came in."""
    from .art import read
    for f, mine in aside.items():
        data = read(f)
        now = read_number(data, f.name)
        if now and key(mine) > key(now):
            write_bytes(f, with_number(data, f.name, mine))
