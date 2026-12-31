"""Update from git, build on this PC, commit and push."""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import layout, version
from .art import blob, read
from .store import Problem, quiet_flags, read_json, write_bytes, write_json

JAR = re.compile(r"^(?P<mod>.+?)-(?P<loader>fabric|forge|neoforge|quilt)-(?P<mc>mc[0-9.]+(?:-[0-9.]+)?|[0-9.]+)"
                 r"-(?P<ver>[0-9][^-]*)\.jar$")
NOT_THE_MOD = re.compile(r"-(sources|dev|javadoc|slim|all)\.jar$")
SECRET = re.compile(rb"mrp_[A-Za-z0-9]{20,}|gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}"
                    rb"|-----BEGIN [A-Z ]*PRIVATE KEY")
TOO_BIG = 10 * 1024 * 1024


# ---- git ---------------------------------------------------------------------------------------------------------
def git(repo, *args, check=True):
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
    r = subprocess.run(["git", "-C", str(repo), "-c", "core.quotepath=off"] + list(args), capture_output=True, env=env,
                       **quiet_flags())
    out = r.stdout.decode("utf-8", "replace")
    if check and r.returncode:
        raise Problem("git %s failed in %s:\n%s" % (args[0], repo, (r.stderr.decode("utf-8", "replace") or out).strip()))
    return out


def each(items, fn):
    """fn for every item, several at a time: starting git is slow on Windows, waiting for it isn't."""
    items = list(items)
    if len(items) < 2:
        return [fn(i) for i in items]
    with ThreadPoolExecutor(8) as pool:
        return list(pool.map(fn, items))


def root(d):
    """The top folder of the repo that d is in, or None. Found without starting git."""
    d = Path(d).resolve()
    return next((p for p in [d] + list(d.parents) if (p / ".git").exists()), None)


def git_folders(base):
    """(the repo's own .git folder, the one it shares with its other worktrees)"""
    own = base / ".git"
    if own.is_file():       # a worktree or submodule: the file says where the real folder is
        own = (base / own.read_text("utf-8").split(":", 1)[1].strip()).resolve()
    shared = own / "commondir"
    return own, (own / shared.read_text("utf-8").strip()).resolve() if shared.is_file() else own


def ref_at(d, ref="HEAD"):
    """(the commit a ref points to or "", the branch if it is HEAD). Read from git's own files, because pages ask this
    for every version and starting git is slow."""
    base, branch = root(d), ""
    if not base:
        return "", ""
    try:
        own, shared = git_folders(base)
        name = ref
        for _ in range(5):
            at = next(((p / name).read_text("utf-8").strip() for p in (own, shared) if (p / name).is_file()), None)
            if at is None:
                packed, at = shared / "packed-refs", ""
                for line in packed.read_text("utf-8").splitlines() if packed.is_file() else []:
                    if line.endswith(" " + name):
                        at = line.split()[0]
            if not at.startswith("ref:"):
                break
            name = at[4:].strip()
            if ref == "HEAD" and name.startswith("refs/heads/"):
                branch = name[11:]
        if re.match(r"^[0-9a-f]{40,64}$", at) or branch and not at and not (shared / "reftable").exists():
            return at, branch
    except (OSError, ValueError, IndexError):
        pass
    return git(base, "rev-parse", "--verify", "-q", ref, check=False).strip(), branch


def head(d):
    """The commit a folder is at, or ""."""
    return ref_at(d)[0]


CONFIGS = {}


def config(d):
    """Git's settings for a folder, asked once until the file changes."""
    base = root(d)
    f = git_folders(base)[1] / "config"
    sig = f.stat().st_mtime_ns, f.stat().st_size
    if CONFIGS.get(str(f), (None,))[0] != sig:
        items = (i.split("\n", 1) for i in git(base, "config", "--list", "-z", check=False).split("\0") if "\n" in i)
        CONFIGS[str(f)] = (sig, dict(items))
    return CONFIGS[str(f)][1]


def upstream(d):
    """The branch on GitHub that a folder follows, as of the last fetch: remote, url, ref there, ref here, commit.
    None if it follows none."""
    if not root(d):
        return None
    branch, c = ref_at(d)[1], config(d)
    remote, ref = c.get("branch.%s.remote" % branch), c.get("branch.%s.merge" % branch, "")
    if not branch or not remote or not c.get("remote.%s.url" % remote) or not ref.startswith("refs/heads/"):
        return None
    track = "refs/remotes/%s/%s" % (remote, ref[11:])
    at = ref_at(d, track)[0]
    return {"remote": remote, "url": c["remote.%s.url" % remote], "ref": ref, "track": track, "commit": at} if at else None


def is_repo(d):
    return bool(head(d))


def status(repo):
    """[(two status letters, path from the top of the repo)]"""
    items = git(repo, "status", "--porcelain", "-z", "--untracked-files=all", "--no-renames").split("\0")
    return [(i[:2], i[3:]) for i in items if len(i) > 3]


def top(repo):
    found = root(repo)
    if not found:
        raise Problem("%s isn't in a git folder" % repo)
    return found


def work_folders(art, versions=None):
    """[(label, folder)] of every git folder of the mod, extra branches last."""
    p = art.profile
    out = [(v, d) for v, d in layout.repos(p["path"]) if not versions or v in versions]
    for b in p.get("extra_branches", []):
        d = art.dir / "branches" / b["branch"]
        if d.is_dir():
            out.append((b["branch"], d))
    return out


def branch_name(repo, version):
    """The naming pattern of version branches, e.g. "mc/%s"."""
    b = git(repo, "rev-parse", "--abbrev-ref", "HEAD").strip()
    return b.replace(version, "%s") if version in b else None


def has_upstream(d):
    return bool(upstream(d))


def online(repo, *args):
    """git for something on GitHub. A connection that fails is tried once more: that usually passes."""
    for last in (False, True):
        try:
            return git(repo, *args)
        except Problem as e:
            if last or not re.search(r"unable to access|onnect|timed out|resolve host|early EOF|hung up|RPC failed", str(e)):
                raise
            time.sleep(1)


def fetch(job, folders):
    """Gets what is new of all these [(label, folder)] at once: GitHub is asked one time which branches changed, and only
    those are fetched. {label: the commit there, or a Problem}"""
    res, urls = {}, {}
    for label, d in folders:
        up = upstream(d)
        urls.setdefault(up["url"], []).append((label, d, up))
    want = {}       # folders that share one .git (worktrees) are one fetch
    for url, items in urls.items():
        job.check()
        try:
            there = dict(reversed(line.split("\t")) for line in
                         online(items[0][1], "ls-remote", items[0][2]["remote"], *sorted({u["ref"] for _, _, u in items})).splitlines())
        except Problem as e:
            res.update((label, e) for label, _, _ in items)
            continue
        for label, d, up in items:
            res[label] = there.get(up["ref"], up["commit"])
            if res[label] != up["commit"]:
                want.setdefault((str(git_folders(root(d))[1]), up["remote"]), []).append((label, d, up))

    def get(item):
        (_, remote), items = item
        try:
            online(items[0][1], "fetch", "--no-tags", remote, *sorted({"+%s:%s" % (u["ref"], u["track"]) for _, _, u in items}))
            return [(label, upstream(d)["commit"]) for label, d, _ in items]
        except Problem as e:
            return [(label, e) for label, _, _ in items]
    job.check()
    for got in each(want.items(), get):
        res.update(got)
    return res


def connect(art, job, versions=None):
    """Version folders that weren't cloned from GitHub (made from a bundle, say) don't know its address, or that their
    branch is already there. Takes the address from the mod's other versions, if those all agree."""
    folders = [(v, d) for v, d in layout.repos(art.profile["path"]) if is_repo(d)]
    address = {d: config(d).get("remote.origin.url", "") for _, d in folders}
    known = {u[:-4] if u.endswith(".git") else u for u in address.values() if u}
    for v, d in folders:
        if versions and v not in versions:
            continue
        if not address[d]:
            if len(known) != 1:
                continue
            git(d, "remote", "add", "origin", next(u for u in address.values() if u))
            job.log("%s: had no GitHub address; now uses the same one as the other versions" % v)
        branch = ref_at(d)[1]
        if not branch or has_upstream(d):
            continue
        there = "refs/remotes/origin/" + branch
        try:
            if git(d, "ls-remote", "--heads", "origin", "refs/heads/" + branch).strip():
                git(d, "fetch", "origin", "+refs/heads/%s:%s" % (branch, there))
                git(d, "branch", "--set-upstream-to=origin/" + branch)
        except Problem as e:
            job.log("%s: %s" % (v, e))


def take_back(base, ours, coming):
    """Undoes exported art in the files a pull is about to change, so git doesn't stop at them."""
    for st, name in status(base):
        f = (base / name).resolve()
        if f not in ours or f not in coming:
            continue
        data = read(f)
        if data is not None and ours[f] is not None and blob(data, f.name) != ours[f]:
            continue   # edited by hand since the export: git will refuse, and nothing is lost
        if st == "??":
            f.unlink()
        else:
            git(base, "checkout", "HEAD", "--", name)


def update(art, job, versions=None, get_new=False):
    """Pulls every version (fast-forward only: nothing local is ever merged or overwritten)."""
    p = art.profile
    connect(art, job, versions)
    for b in p.get("extra_branches", []):
        d = art.dir / "branches" / b["branch"]
        if not d.is_dir():
            repos = layout.repos(p["path"])
            url = b.get("repo") or git(repos[0][1], "remote", "get-url", "origin").strip()
            job.log("Getting the %s branch" % b["branch"])
            d.parent.mkdir(parents=True, exist_ok=True)
            job.run(["git", "clone", "--branch", b["branch"], "--single-branch", url, str(d)], art.dir)
    problems, changed = [], set()
    folders = work_folders(art, versions)
    if not folders:
        raise Problem("No version folders in %s" % p["path"])
    job.log("Asking GitHub what is new")
    bundles = {label: Path(p["path"]) / "incoming" / (label + ".bundle") for label, _ in folders}
    got = fetch(job, [(label, d) for label, d in folders if is_repo(d) and not bundles[label].is_file() and has_upstream(d)])
    known = art.targets(), art.lang.folders()
    for label, d in folders:
        job.check()
        if not is_repo(d):
            problems.append("%s: not a git folder" % label)
            continue
        base = top(d)
        before, bundle = head(d), bundles[label]
        try:
            if bundle.is_file():
                b = git(d, "rev-parse", "--abbrev-ref", "HEAD").strip()
                new = "refs/remotes/incoming/" + b
                git(d, "fetch", str(bundle), "+%s:%s" % (b, new))
            elif label in got:
                new = got[label]
                if isinstance(new, Problem):
                    raise new
            else:
                job.log("%s: this branch isn't on GitHub yet" % label)
                continue
            names = [] if new == before else [n for n in git(d, "diff", "--name-only", "-z", "--no-renames", "HEAD..." + new).split("\0") if n]
            if names:
                coming = {(base / n).resolve() for n in names}
                take_back(base, art.art_files(base, known=known), coming)
                aside = version.set_aside(base, coming)
                try:
                    git(d, "merge", "--ff-only", new)
                finally:
                    version.put_back(aside)
            if bundle.is_file():
                done = bundle.parent / "applied"
                done.mkdir(exist_ok=True)
                shutil.move(str(bundle), str(done / (label + time.strftime("-%Y%m%d-%H%M%S.bundle"))))
        except Problem as e:
            problems.append("%s: %s" % (label, e))
            job.log("%s: could not update" % label)
            continue
        if names:
            job.log("%s: updated" % label)
            for line in git(d, "log", "--oneline", before + "..HEAD").splitlines()[:10]:
                job.log("    " + line)
            changed.update((base / n).resolve() for n in names)
        else:
            job.log("%s: up to date" % label)
    if get_new and layout.repos(p["path"]) and layout.repos(p["path"])[0][1] != Path(p["path"]):
        v0, d0 = layout.repos(p["path"])[-1]
        pattern = branch_name(d0, v0)
        if pattern:
            url = git(d0, "remote", "get-url", "origin").strip()
            have = {v for v, _ in layout.repos(p["path"])}
            for line in git(d0, "ls-remote", "--heads", "origin", pattern % "*").splitlines():
                name = line.split("refs/heads/")[-1]
                v = name[len(pattern.split("%s")[0]):]
                if layout.VERSION.match(v) and v not in have:
                    job.log("Getting new version %s" % v)
                    job.run(["git", "clone", "--branch", name, "--single-branch", url,
                             str(Path(p["path"]) / v)], p["path"])
    if changed:
        art.pulled(changed)
    if art.state["imported"]:
        art.import_art(job.log)
        art.lang.sync(job.log)
    if problems:
        same = {}       # GitHub out of reach is one problem, not one per version
        for line in problems:
            label, why = line.split(": ", 1)
            same.setdefault(why, []).append(label)
        raise Problem("Not updated:\n" + "\n".join("%s: %s" % (", ".join(ls), why) for why, ls in same.items()))


def commit_plan(art, versions=None):
    """What a commit would hold, per version: art, other changed files, new files (ticked by hand), refused files."""
    known = art.targets(), art.lang.folders()

    def look(item):
        label, d = item
        if not is_repo(d):
            return None
        base = top(d)
        ours = art.art_files(base, known=known)
        row = {"label": label, "art": [], "code": [], "new": [], "refused": [], "ahead": 0}
        for st, name in status(d):
            f = base / name
            data = read(f) if f.is_file() else b""
            if (st == "??" and name.endswith(".jar")) or len(data or b"") > TOO_BIG or SECRET.search(data or b""):
                row["refused"].append(name)
            elif f.resolve() in ours:
                row["art"].append(name)
            elif st == "??":
                row["new"].append(name)
            else:
                row["code"].append(name)
        up = upstream(d)
        ahead = git(d, "rev-list", "--count", up["commit"] + "..HEAD", check=False).strip() if up and up["commit"] != head(d) else ""
        row["ahead"] = int(ahead) if ahead.isdigit() else 0
        return row
    return [r for r in each(work_folders(art, versions), look) if r]


def push(ready):
    """Pushes [(label, folder, files)], versions that share one .git over one connection, others several at a time.
    [(label, files, what went wrong or None)]"""
    groups = {}
    for item in ready:
        up = upstream(item[1])
        k = (str(git_folders(root(item[1]))[1]), up["remote"]) if up else (item[0], None)
        groups.setdefault(k, []).append((item, up))

    def one(label, d, n, up):
        try:
            online(d, "push", *(["-u", "origin", "HEAD"] if not up else [up["remote"], "HEAD:" + up["ref"]]))
            return label, n, None
        except Problem as e:
            return label, n, e

    def send(items):
        if len(items) > 1:
            try:
                online(items[0][0][1], "push", items[0][1]["remote"], *["%s:%s" % (head(i[1]), up["ref"]) for i, up in items])
                return [(i[0], i[2], None) for i, _ in items]
            except Problem:
                pass        # one by one, to see which one GitHub doesn't take
        return [one(*i, up) for i, up in items]
    return [r for got in each(groups.values(), send) for r in got]


def commit(art, job, message, versions=None, include_new=False, ci=False, sprites_only=False):
    """Commits and pushes. Unless ci is set, GitHub is told not to build it ([skip ci])."""
    message = (message or "").strip()
    if not message:
        raise Problem("Write a line about what changed first")
    connect(art, job, versions)
    plan = {r["label"]: r for r in commit_plan(art, versions)}
    known = art.targets(), art.lang.folders()
    problems, ready = [], []
    for label, d in work_folders(art, versions):
        job.check()
        r = plan.get(label)
        if not r:
            problems.append("%s: not a git folder" % label)
            continue
        base = top(d)
        files = r["art"] + r["code"] + (r["new"] if include_new else [])
        if sprites_only:
            ours = art.art_files(base, texts=False, known=known)
            files = [n for n in r["art"] if (base / n).resolve() in ours]
            r["refused"], r["new"] = [], []
        for n in r["refused"]:
            job.log("%s: left out %s (a jar, a very big file, or something that looks like a key)" % (label, n))
        if r["new"] and not include_new:
            job.log("%s: left out %d new files that aren't art or texts" % (label, len(r["new"])))
        try:
            if files:
                git(base, "reset", "-q")
                for i in range(0, len(files), 100):
                    git(base, "add", "-A", "--", *files[i:i + 100])
                git(base, "commit", "-m", message if ci else message + "\n\n[skip ci]")
            elif not r["ahead"]:
                job.log("%s: nothing to commit" % label)
                continue
            ready.append((label, d, len(files)))
        except Problem as e:
            problems.append("%s: %s" % (label, e))
            job.log("%s: failed" % label)
    job.check()
    pushed = 0
    for label, n, e in push(ready):
        if e:
            problems.append("%s: %s" % (label, e))
            job.log("%s: failed" % label)
        else:
            pushed += 1
            job.log("%s: %d files committed and pushed" % (label, n) if n else "%s: pushed what was committed before" % label)
    if problems:
        raise Problem("Not pushed:\n" + "\n".join(problems))
    return pushed


# ---- building ----------------------------------------------------------------------------------------------------
def java_for(profile, version, loader):
    """The Java a build runs on: the one its Minecraft version uses, unless the mod's settings say otherwise."""
    special = profile.get("java", {})
    for k in ("%s/%s" % (version, loader), version, loader):
        if k in special:
            return int(special[k])
    v = (layout.version_key(version) + (0, 0, 0))[:3] if layout.VERSION.match(version) else (1, 21, 0)
    if v[0] >= 26:
        return 25
    if v >= (1, 20, 5):
        return 21
    if v >= (1, 18, 0):
        return 17
    return 16 if v >= (1, 17, 0) else 8


def find_jdk(major, settings):
    places = [Path(p) for p in settings.get("java_folders", [])] + [Path.home() / ".jdks"]
    for base in (os.environ.get("ProgramFiles"), "/usr/lib/jvm"):
        if base:
            places += [Path(base)] if base.startswith("/") else [Path(base) / n for n in (
                "Eclipse Adoptium", "Java", "Microsoft", "Zulu", "Amazon Corretto", "BellSoft")]
    found = []
    for b in places:
        for d in (b.iterdir() if b.is_dir() else []):
            exe = d / "bin" / ("javac.exe" if sys.platform == "win32" else "javac")
            m = re.search(r'JAVA_VERSION="(?:1\.)?(\d+)([^"]*)"', (read(d / "release") or b"").decode("utf-8", "replace"))
            if m and int(m.group(1)) == major and exe.is_file():
                found.append((layout.version_key(m.group(2)), str(d)))
    return Path(max(found)[1]) if found else None


def jar_name(profile, project, version, loader, built):
    """<mod>-<loader>-mc<Minecraft versions>-<mod version>.jar, which is what the upload step reads."""
    m = JAR.match(built)
    if m and m.group("mc").startswith("mc"):
        return built
    props = {}
    for d in (project.parent, project):
        props.update(layout.properties(d / "gradle.properties"))
    tail = re.search(r"-(\d[^-]*)\.jar$", built)
    ver = props.get("mod_version") or (m.group("ver") if m else tail.group(1) if tail else "")
    if not ver:
        raise Problem("Can't tell the mod version of %s" % built)
    stem = profile.get("jar_name") or props.get("mod_id") or profile.get("mod_id") or "mod"
    return "%s-%s-mc%s-%s.jar" % (stem, loader, props.get("mc_label", version), ver)


def set_aside(jars, name, version):
    """Moves older jars for the same loader and Minecraft version to jars/old."""
    new = JAR.match(name)
    for f in jars.glob("*.jar"):
        m = JAR.match(f.name)
        if m and new and f.name != name and m.group("mod") == new.group("mod") and \
                m.group("loader") == new.group("loader") and m.group("mc") in (new.group("mc"), version, "mc" + version):
            (jars / "old").mkdir(exist_ok=True)
            shutil.move(str(f), str(jars / "old" / f.name))


def jars_dir(profile):
    return Path(profile["path"]) / profile.get("jars", "jars")


def needed(store, profile, version, loader):
    """[(folder, jar)] of the mods this one builds against."""
    out = []
    for n in profile.get("needs", []):
        other = store.profile(n["mod"])
        fits = [f for f in jars_dir(other).glob("*.jar") for m in [JAR.match(f.name)]
                if m and m.group("loader") == loader and
                (m.group("mc") in (version, "mc" + version) or m.group("mc").endswith("-" + version))]
        if not fits:
            raise Problem("No %s jar for %s %s. Build that mod first." % (other["name"], loader, version))
        out.append((n.get("into", "libs"), max(fits, key=lambda f: f.stat().st_mtime)))
    return out


def needed_jars(store, profile, project, version, loader, job):
    """Copies jars of the mods this one builds against into its libs folder."""
    for into, best in needed(store, profile, version, loader):
        libs = project / into
        libs.mkdir(exist_ok=True)
        mod = JAR.match(best.name).group("mod")
        for f in libs.glob(mod + "-*.jar"):
            if f.name != best.name:
                f.unlink()
        write_bytes(libs / best.name, best.read_bytes())
        job.log("  using %s" % best.name)


INTERESTING = re.compile(r"error:|warning: \[removal\]|FAILURE:|What went wrong|Caused by:|FAILED|Exception|"
                         r"BUILD FAILED|A problem|Could not|cannot find symbol|symbol:|location:")


def short_report(lines):
    """The lines of a failed build that say why, with a little around them."""
    keep = set()
    for i, l in enumerate(lines):
        if INTERESTING.search(l) and not l.lstrip().startswith("at "):
            keep.update(range(max(0, i - 1), min(len(lines), i + 5)))
    keep.update(range(max(0, len(lines) - 15), len(lines)))
    out, last = [], -1
    for i in sorted(keep):
        if i != last + 1 and out:
            out.append("  ...")
        out.append(lines[i])
        last = i
    return out[:220]


def gradle(job, project, args, env):
    name = "gradlew.bat" if sys.platform == "win32" else "gradlew"
    if not (project / name).is_file():
        raise Problem("No %s in %s" % (name, project))
    cmd = [str(project / name)] if sys.platform == "win32" else ["sh", str(project / name)]
    return job.run(cmd + args, project, env=env, check=False)


def clear_caches(project):
    """Gradle's own caches for this project go stale now and then. Gradle makes them again."""
    shutil.rmtree(str(project / ".gradle"), ignore_errors=True)
    m = re.search(rb"gradle-([0-9.]+)-(?:bin|all)\.zip", read(project / "gradle/wrapper/gradle-wrapper.properties") or b"")
    if m:
        home = Path(os.environ.get("GRADLE_USER_HOME") or Path.home() / ".gradle")
        for sub in ("groovy-dsl", "kotlin-dsl", "scripts", "scripts-remapped"):
            shutil.rmtree(str(home / "caches" / m.group(1).decode() / sub), ignore_errors=True)


def fingerprint(store, profile, repo, project, version, loader, major):
    """Changes whenever something that goes into this jar does: the files of the version folder as they are now (also when
    not committed yet), the jars it builds against, Java and the build settings. "" if that can't be told."""
    if not is_repo(project):
        return ""
    base, mine = top(project), project.resolve()
    skip = [d.resolve() for _, d in layout.loader_projects(repo) if d.resolve() != mine and d.resolve() not in mine.parents]
    skip += [mine / n.get("into", "libs") for n in profile.get("needs", [])] + [jars_dir(profile).resolve(), base / ".github"]
    skip = [s.relative_to(base).as_posix() + "/" for s in skip if base in s.parents]
    files = {}
    for line in git(base, "ls-tree", "-r", "-z", "HEAD").split("\0"):
        if "\t" in line:
            meta, name = line.split("\t", 1)
            files[name] = meta.split()[2]
    dirty = []
    for st, name in status(base):
        if st == "??" and name.endswith(".jar"):
            continue
        files.pop(name, None)
        if (base / name).is_file():
            dirty.append(name)
    for i in range(0, len(dirty), 100):     # as git would store them, so that a commit in between changes nothing
        part = dirty[i:i + 100]
        files.update(zip(part, git(base, "hash-object", "--", *part).split()))
    # Notes for people aren't in the jar.
    use = {n: h for n, h in files.items() if not n.startswith(tuple(skip)) and not (n.endswith(".md") and "src/" not in n)}
    jars = [(into, f.name, blob(f.read_bytes(), f.name)) for into, f in needed(store, profile, version, loader)]
    return hashlib.sha1(json.dumps([sorted(use.items()), jars, major, profile.get("build_args"), profile.get("jar_name")]).encode()).hexdigest()


STALE = re.compile(r"from cache|Could not load compiled classes|Corrupt|cache entry")
SHARED = re.compile(r"waiting to lock|being used by another process|AccessDenied|Unable to delete|OutOfMemory|insufficient memory")


def at_once(settings):
    """How many builds run at the same time."""
    return max(1, min(8, int(settings.get("builds_at_once") or min(3, max(1, (os.cpu_count() or 4) // 4)))))


class Part:
    """The log of one build. Several at once would be a jumble, so each goes to the job's log in one piece."""

    def __init__(self, job, live):
        self.job, self.live, self.lines = job, live, []

    def log(self, line=""):
        self.lines += str(line).split("\n")
        if self.live:
            self.job.log(line)

    def mark(self):
        return len(self.lines)

    def since(self, n):
        return self.lines[n:]

    def run(self, *args, **kw):
        return self.job.run(*args, log=self.log, **kw)

    def close(self):
        if not self.live:
            self.job.log("\n".join(self.lines))


def build(store, art, job, versions=None, loaders=None, tests=False, install=True, stop_early=True, rebuild=False):
    """Builds jars into the mod's jars folder. A failure leaves a report to paste into a chat. A version that didn't change
    since its jar was built keeps that jar, unless rebuild is set."""
    p = art.profile
    for n in p.get("hold_if", []):
        if (Path(p["path"]) / n).exists():
            raise Problem("%s is waiting in the mod's folder. Apply it first (with the mod's own script)." % n)
    todo = [(v, l, d, repo) for v, repo in layout.repos(p["path"]) if not versions or v in versions
            for l, d in layout.loader_projects(repo) if not loaders or l in loaders]
    if not todo:
        raise Problem("Nothing to build")
    if len(todo) > 1:   # newest first: a mistake shows up in minutes, not at the end
        todo.reverse()
    out = jars_dir(p)
    out.mkdir(parents=True, exist_ok=True)
    results, failed, again, work = {}, {}, [], []
    lock, begun = threading.Lock(), time.time()
    built = read_json(art.dir / "built.json") or {}

    def look(item):
        v, l, d, repo = item
        try:
            return fingerprint(store, p, repo, d, v, l, java_for(p, v, l))
        except (Problem, OSError):
            return ""       # the build itself says what is wrong

    def fail(k, item, why, lines, started):
        v, l, d, _ = item
        results[k] = {"version": v, "loader": l, "ok": False, "why": why, "minutes": minutes(started)}
        failed[k] = (v, l, d, why, lines)

    for item, mark in zip(todo, each(todo, look)):
        job.check()
        v, l, d, _ = item
        k = "%s/%s" % (v, l)
        was = built.get(k, {})
        if not (mark and not rebuild and was.get("mark") == mark and (was.get("tested") or not tests) and
                blob(read(out / was["jar"]) or b"", was["jar"]) == was["hash"]):
            work.append((k, item, mark))
            continue
        job.log("== %s %s: nothing changed, keeping %s" % (v, l, was["jar"]))
        results[k] = {"version": v, "loader": l, "ok": True, "jar": was["jar"], "kept": True, "minutes": 0}
        try:
            if install:
                put_in_game(p, v, l, out / was["jar"], job)
        except Problem as e:
            job.log("  FAILED: %s" % e)
            fail(k, item, str(e), [], time.time())
            if stop_early:
                work = []
                break
    several = 1 if tests else min(at_once(store.settings()), len(work))     # tests start games, which share a port
    running, done = [], [0]

    def show():
        job.step = "build, %d of %d done%s" % (done[0], len(work), " (now %s)" % ", ".join(running) if running else "")

    def one(entry, alone):
        """Builds one jar. Not alone, a build that may have failed over something shared is put off until it is."""
        k, item, mark = entry
        v, l, d, _ = item
        if job_over():
            return
        log = Part(job, live=alone)
        major = java_for(p, v, l)
        jdk = find_jdk(major, store.settings())
        with lock:
            running.append("%s %s" % (v, l))
            show()
        log.log("== %s %s (Java %d)" % (v, l, major))
        started = time.time()
        try:
            if not jdk:
                raise Problem("Java %d isn't installed (Windows: winget install EclipseAdoptium.Temurin.%d.JDK)"
                              % (major, major))
            needed_jars(store, p, d, v, l, log)
            env = dict(os.environ, JAVA_HOME=str(jdk))
            for f in (d / "build" / "libs").glob("*.jar"):
                f.unlink()
            plain = args = p.get("build_args", ["build"]) + ["--console=plain", "--no-daemon"]
            if not tests:
                for t in p.get("test_tasks_in_build", {}).get(l, []):
                    args = args + ["-x", t]
            code = gradle(log, d, args, env)
            text = "\n".join(log.lines)
            if code and args != plain and re.search(r"Task '[^']*' not found", text):
                log.log("  this version doesn't have those tests")
                args, before = plain, log.mark()
                code = gradle(log, d, args, env)
                text = "\n".join(log.since(before))
            if code and STALE.search(text) or code and not alone and SHARED.search(text):
                if not alone:
                    log.log("  trying this one again when the others are done")
                    with lock:
                        again.append(entry)
                    return
                log.log("  Gradle's caches look stale: clearing them and trying once more")
                clear_caches(d)
                code = gradle(log, d, args + ["--no-configuration-cache"], env)
            if code:
                raise Problem("the build failed")
            made = [f for f in (d / "build" / "libs").glob("*.jar") if not NOT_THE_MOD.search(f.name)]
            if not made:
                raise Problem("the build made no jar")
            if tests:
                for t in p.get("test_tasks", {}).get(l, []):
                    log.log("  testing: %s" % t)
                    if gradle(log, d, [t, "--console=plain", "--no-daemon"], env):
                        raise Problem("the test %s failed" % t)
            jar = max(made, key=lambda f: f.stat().st_size)
            name = jar_name(p, d, v, l, jar.name)
            with lock:
                set_aside(out, name, v)
                shutil.copyfile(str(jar), str(out / name))
                log.log("  made %s" % name)
                built[k] = {"mark": mark, "jar": name, "hash": blob(read(out / name), name), "tested": bool(tests)}
                write_json(art.dir / "built.json", built)
                if install:
                    put_in_game(p, v, l, out / name, log)
                results[k] = {"version": v, "loader": l, "ok": True, "jar": name, "minutes": minutes(started)}
        except Problem as e:
            log.log("  FAILED: %s" % e)
            with lock:
                fail(k, item, str(e), short_report(log.lines), started)
        finally:
            log.close()
            with lock:
                running.remove("%s %s" % (v, l))
                done[0] += k in results
                show()

    def job_over():
        job.check()
        return bool(failed) and stop_early
    if several > 1:
        job.log("%d to build, %d at a time. Each one's log follows when it is done." % (len(work), several))
        with ThreadPoolExecutor(several) as pool:
            for f in [pool.submit(one, w, False) for w in work]:
                f.result()
        work_left = list(again)
    else:
        work_left = work
    for w in work_left:
        one(w, True)
    job.check()
    order = ["%s/%s" % (v, l) for v, l, _, _ in todo]
    job.results = [results[k] for k in order if k in results]
    kept = sum(bool(r.get("kept")) for r in job.results)
    job.log("Jars: %d built, %d kept because nothing changed" % (sum(r["ok"] for r in job.results) - kept, kept) +
            (", in %d min %02d s (%d at a time)" % (*divmod(int(time.time() - begun), 60), several) if work else ""))
    if failed:
        job.report = report(p, [failed[k] for k in order if k in failed], job.results, len(todo))
        raise Problem("%d of %d builds failed. The report for the chat is ready to copy." % (len(failed), len(todo)))
    return job.results


def minutes(started):
    return round((time.time() - started) / 60, 1)


def report(p, failed, results, total):
    out = ["Build report: %s, %s" % (p["name"], time.strftime("%Y-%m-%d %H:%M")),
           "Built fine: " + (", ".join("%s %s" % (r["version"], r["loader"]) for r in results if r["ok"]) or "none"),
           "Not tried: %d" % (total - len(results))]
    for v, l, d, why, lines in failed:
        commit_id = git(d, "log", "-1", "--format=%h %s", check=False).strip() if is_repo(d) else ""
        out += ["", "### %s %s: %s" % (v, l, why), "Last commit: " + commit_id, "```"] + lines + ["```"]
    home = str(Path.home())
    return "\n".join(out).replace(home, "~").replace(home.replace("\\", "/"), "~")


def put_in_game(p, version, loader, jar, job):
    for i in p.get("install", []):
        if i.get("version") != version or i.get("loader") != loader:
            continue
        mods = Path(os.path.expandvars(i["mods_folder"]))
        if not mods.is_dir():
            raise Problem("No such mods folder: %s" % mods)
        there = {f for g in i.get("replaces", []) for f in mods.glob(g)} - {mods / jar.name}
        if not there and read(mods / jar.name) == jar.read_bytes():
            continue        # already in the game
        keep = jar.parent / "old" / "from-game"
        try:
            for g in i.get("replaces", []):
                for f in mods.glob(g):
                    keep.mkdir(parents=True, exist_ok=True)
                    shutil.move(str(f), str(keep / f.name))
            shutil.copyfile(str(jar), str(mods / jar.name))
        except OSError as e:
            raise Problem("The jar is built, but couldn't be put in the game (is it running?): %s" % e)
        job.log("  put in %s" % mods.parent.parent.name)
