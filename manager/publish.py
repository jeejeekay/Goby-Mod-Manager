"""Uploads finished jars to Modrinth and CurseForge. Keys are only ever held in memory."""
import io
import json
import os
import re
import time
import urllib.error
import urllib.request
import uuid
import zipfile
from pathlib import Path

from . import layout
from .release import JAR, jars_dir
from .store import Problem

MODRINTH = os.environ.get("MOD_MANAGER_MODRINTH", "https://api.modrinth.com/v2")
CURSEFORGE = os.environ.get("MOD_MANAGER_CURSEFORGE", "https://minecraft.curseforge.com/api")
AGENT = "mod-manager/1.0"
LOADER_NAMES = {"fabric": "Fabric", "forge": "Forge", "neoforge": "NeoForge", "quilt": "Quilt"}
FABRIC_API = {"modrinth": "fabric-api", "curseforge": "fabric-api"}
# Ids a jar may require that aren't other mods.
BUILT_IN = {"minecraft", "java", "fabricloader", "forge", "neoforge", "fabric", "fabric-api", "quilt_loader", "javafml"}
KEYS = {}


class Refused(Problem):
    """A site answered with an error."""

    def __init__(self, code, text):
        super().__init__(text)
        self.code = code


def call(url, headers=None, body=None, kind=None, method=None):
    h = {"User-Agent": AGENT}
    h.update(headers or {})
    if kind:
        h["Content-Type"] = kind
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data=body, headers=h, method=method), timeout=300) as r:
            return json.loads(r.read().decode("utf-8") or "null")
    except urllib.error.HTTPError as e:
        text = e.read().decode("utf-8", "replace")[:500]
        hint = " (is the key right?)" if e.code in (401, 403) else ""
        raise Refused(e.code, "%s answered %d%s: %s" % (url.split("/")[2], e.code, hint, text))
    except (urllib.error.URLError, OSError) as e:
        raise Problem("Can't reach %s: %s" % (url.split("/")[2], getattr(e, "reason", e)))


def set_key(site, value):
    if site not in ("modrinth", "curseforge"):
        raise Problem("Unknown site")
    value = (value or "").strip()
    if value and (len(value) < 20 or re.search(r"[\x00-\x20\x7f]", value)):
        raise Problem("That doesn't look like a key (%d characters)" % len(value))
    KEYS[site] = value


def key(site):
    return KEYS.get(site) or os.environ.get(site.upper() + "_TOKEN", "").strip()


def modrinth(path):
    """Reads from Modrinth, with the key if there is one: without it, projects that aren't public don't exist."""
    return call(MODRINTH + path, {"Authorization": key("modrinth")} if key("modrinth") else {})


def project_id(site, value):
    """The id or short name out of whatever was typed: also a link to the project's page."""
    value = str(value or "").strip().split("?")[0].split("#")[0].rstrip("/")
    if site == "modrinth":
        m = re.search(r"modrinth\.com/[a-z]+/([^/]+)", value)
        value = m.group(1) if m else value
        if value and not re.match(r"^[\w!@$()`.+,\"\-']{3,64}$", value):
            raise Problem("%r is not a Modrinth project id" % value)
    elif value and not value.isdigit():
        raise Problem("The CurseForge project id is a number. It is under About Project on the mod's CurseForge page.")
    return value


def find_modrinth(name):
    """(the project's real id, file names already there), or a Problem that says what to do."""
    try:
        real = modrinth("/project/" + name)["id"]
        return real, {f["filename"] for v in modrinth("/project/%s/version" % real) for f in v["files"]}
    except Refused as e:
        if e.code not in (401, 403, 404):
            raise
        if not key("modrinth"):
            raise Problem("Modrinth shows no public project called %s. If it is still a draft or in review, set the "
                          "Modrinth key in the Upload step and make the plan again." % name)
        raise Problem("Modrinth shows no project called %s to this key. Check that the key is allowed Read projects, "
                      "Read versions and Create versions, that it belongs to an account that owns the project, and that "
                      "the id under Settings is right." % name)


# ---- version ranges ----------------------------------------------------------------------------------------------
def ver(v):
    p = [int(x) for x in re.findall(r"\d+", v.split("-")[0].split("+")[0])]
    return tuple((p + [0, 0, 0])[:3])


def in_fabric(v, spec):
    if isinstance(spec, list):
        return any(in_fabric(v, s) for s in spec)
    for c in str(spec).split():
        m = re.match(r"^(>=|<=|>|<|=|~|\^)?(.+)$", c)
        op, x = m.group(1) or "=", m.group(2)
        if x == "*":
            continue
        if x.endswith((".x", ".*")):
            if not (v + ".").startswith(x[:-1]):
                return False
            continue
        a, b = ver(v), ver(x)
        ok = {">=": a >= b, "<=": a <= b, ">": a > b, "<": a < b, "=": a == b,
              "~": a >= b and a[:2] == b[:2], "^": a >= b and a[0] == b[0]}[op]
        if not ok:
            return False
    return True


def in_maven(v, spec):
    spec = spec.strip()
    if not spec or spec == "*":
        return True
    if spec[0] not in "[(":
        return ver(v) >= ver(spec)
    parts = spec[1:-1].split(",")
    lo, hi = parts[0].strip(), parts[-1].strip()
    if lo and (ver(v) < ver(lo) or (spec[0] == "(" and ver(v) == ver(lo))):
        return False
    return not (hi and (ver(v) > ver(hi) or (spec[-1] == ")" and ver(v) == ver(hi))))


def in_name(v, mc):
    lo, _, hi = mc.partition("-")
    hi = hi or lo
    if ver(v) < ver(lo):
        return False
    return ver(v)[:2] <= ver(hi)[:2] if hi.count(".") == 1 else ver(v) <= ver(hi)


def inside_jar(path):
    """(Minecraft test, required mod ids, needs Fabric API, version) from the jar's own files."""
    with zipfile.ZipFile(str(path)) as z:
        names = z.namelist()
        if "fabric.mod.json" in names:
            j = json.loads(z.read("fabric.mod.json").decode("utf-8"), strict=False)
            dep = j.get("depends", {})
            return (lambda v: in_fabric(v, dep.get("minecraft", "*")), list(dep),
                    "fabric-api" in dep or "fabric" in dep, j.get("version"))
        for n in ("META-INF/neoforge.mods.toml", "META-INF/mods.toml"):
            if n in names:
                text = re.sub(r"(?m)^\s*#.*$", "", z.read(n).decode("utf-8", "replace"))
                rng, req = "*", []
                for blk in re.split(r"\[\[dependencies", text)[1:]:
                    mid = re.search(r"modId\s*=\s*[\"']([^\"']+)", blk)
                    r = re.search(r"versionRange\s*=\s*[\"']([^\"']*)", blk)
                    if mid and mid.group(1) == "minecraft" and r:
                        rng = r.group(1)
                    if mid and re.search(r"mandatory\s*=\s*true|type\s*=\s*[\"']required", blk):
                        req.append(mid.group(1))
                return lambda v: in_maven(v, rng), req, False, None
    raise Problem("%s has no mod information inside" % path.name)


# ---- plan --------------------------------------------------------------------------------------------------------
def changelog(profile):
    f = jars_dir(profile) / "changelog.md"
    return f.read_text(encoding="utf-8-sig").strip() if f.is_file() else ""


def cf_done(profile):
    f = jars_dir(profile) / ".uploaded-curseforge.txt"
    return set(f.read_text(encoding="utf-8-sig").split("\n")) if f.is_file() else set()


def plan(profile):
    """What an upload would do, jar by jar, oldest Minecraft first."""
    up = {k: project_id(k, profile.get("upload", {}).get(k)) for k in ("modrinth", "curseforge")}
    folder = jars_dir(profile)
    notes, jobs = [], []
    if not up.get("modrinth") and not up.get("curseforge"):
        raise Problem("This mod has no Modrinth or CurseForge project id yet. Add them under Settings.")
    for site in ("modrinth", "curseforge"):
        if not up.get(site):
            notes.append("No %s project id: that site is skipped." % site.capitalize())
    releases = [r["version"] for r in call(MODRINTH + "/tag/game_version")
                if r["version_type"] == "release" and re.match(r"^\d+(\.\d+)+$", r["version"])]
    there = set()
    if up["modrinth"]:
        try:
            up["modrinth"], there = find_modrinth(up["modrinth"])
        except Problem as e:
            if not up["curseforge"]:
                raise
            notes.append("Nothing goes to Modrinth this time. " + str(e))
            up["modrinth"] = ""
    done = cf_done(profile)
    pages = profile.get("upload", {}).get("pages", {})
    for f in sorted(folder.glob("*.jar")):
        m = JAR.match(f.name)
        if not m or not m.group("mc").startswith("mc"):
            notes.append("%s is skipped: its name doesn't say loader and Minecraft version. Build it again here." % f.name)
            continue
        fits, req, fabric_api, inner = inside_jar(f)
        if inner and "$" not in inner and inner != m.group("ver"):
            raise Problem("%s: the name says %s, the jar says %s" % (f.name, m.group("ver"), inner))
        mc = m.group("mc")[2:]
        versions = sorted({v for v in releases if in_name(v, mc) and fits(v)}, key=ver)
        if not versions:
            raise Problem("%s: no Minecraft release fits both its name and its own range" % f.name)
        needs = [FABRIC_API] if fabric_api else []
        for r in req:
            if r in BUILT_IN or r.startswith("fabric-"):
                continue
            page = pages.get(r)
            if page is None:
                notes.append("%s requires %s, which has no page in Settings, so it won't be listed as a dependency." %
                             (f.name, r))
            elif page:
                needs.append({"modrinth": page, "curseforge": page} if isinstance(page, str) else page)
        jobs.append({"file": f.name, "size": f.stat().st_size, "stamp": f.stat().st_mtime_ns,
                     "loader": m.group("loader"), "version": m.group("ver"), "minecraft": versions, "needs": needs,
                     "title": "%s %s (%s %s)" % (profile["name"], m.group("ver"), LOADER_NAMES[m.group("loader")], mc),
                     "modrinth": bool(up.get("modrinth")) and f.name not in there,
                     "curseforge": bool(up.get("curseforge")) and f.name not in done})
    jobs.sort(key=lambda j: (ver(j["minecraft"][0]), j["loader"]))
    text = changelog(profile)
    if not text:
        notes.append("The changelog is empty.")
    mods = {j["version"] for j in jobs}
    if len(mods) > 1:
        notes.append("The jars are from different mod versions: %s." % ", ".join(sorted(mods)))
    return {"id": uuid.uuid4().hex, "projects": up, "jobs": jobs, "notes": sorted(set(notes)), "changelog": text}


def multipart(json_name, value, path):
    b = uuid.uuid4().hex
    out = io.BytesIO()
    out.write(("--%s\r\nContent-Disposition: form-data; name=\"%s\"\r\nContent-Type: application/json\r\n\r\n%s\r\n"
               % (b, json_name, json.dumps(value))).encode("utf-8"))
    out.write(("--%s\r\nContent-Disposition: form-data; name=\"file\"; filename=\"%s\"\r\n"
               "Content-Type: application/java-archive\r\n\r\n" % (b, path.name)).encode("utf-8"))
    out.write(path.read_bytes())
    out.write(("\r\n--%s--\r\n" % b).encode())
    return out.getvalue(), "multipart/form-data; boundary=" + b


def upload(profile, the_plan, job, sites, channel="release", record=lambda *_: None):
    """Carries out a plan the person has seen. Stops at the first refusal; running again goes on from there.
    record(site, job, notes, channel) is called for every file that went up."""
    up, folder = the_plan["projects"], jars_dir(profile)
    if channel not in ("release", "beta", "alpha"):
        raise Problem("Unknown release type")
    text = the_plan["changelog"]
    if not text:
        raise Problem("Write a changelog first")
    if changelog(profile) != text:
        raise Problem("The changelog changed since the plan was made. Look at the plan again.")
    for site in sites:
        if not key(site):
            raise Problem("No %s key" % site)
    for j in the_plan["jobs"]:
        f = folder / j["file"]
        if not f.is_file() or f.stat().st_mtime_ns != j["stamp"]:
            raise Problem("%s changed since the plan was made. Look at the plan again." % j["file"])
    ids, cf = {}, {}
    if "modrinth" in sites:
        for slug in {n["modrinth"] for j in the_plan["jobs"] if j["modrinth"] for n in j["needs"] if n.get("modrinth")}:
            ids[slug] = modrinth("/project/" + slug)["id"]
    if "curseforge" in sites:
        h = {"X-Api-Token": key("curseforge")}
        types = {t["id"]: t["slug"] for t in call(CURSEFORGE + "/game/version-types", h)}
        for v in call(CURSEFORGE + "/game/versions", h):
            slug = types.get(v["gameVersionTypeID"], "")
            group = "mc" if slug.startswith("minecraft-") else slug
            cf[(group, v["name"])] = v["id"]
    count = 0
    for j in the_plan["jobs"]:
        job.check()
        f = folder / j["file"]
        if "modrinth" in sites and j["modrinth"]:
            body, kind = multipart("data", {
                "project_id": up["modrinth"], "name": j["title"], "version_number": j["version"], "changelog": text,
                "dependencies": [{"project_id": ids[n["modrinth"]], "dependency_type": "required"}
                                 for n in j["needs"] if n.get("modrinth")],
                "game_versions": j["minecraft"], "version_type": channel, "loaders": [j["loader"]], "featured": False,
                "status": "listed", "file_parts": ["file"], "primary_file": "file"}, f)
            call(MODRINTH + "/version", {"Authorization": key("modrinth")}, body, kind)
            j["modrinth"] = False
            record("modrinth", j, text, channel)
            job.log("Modrinth: %s" % j["file"])
            count += 1
            time.sleep(1)
        if "curseforge" in sites and j["curseforge"]:
            versions = []
            for v in j["minecraft"]:
                if ("mc", v) not in cf:
                    raise Problem("CurseForge doesn't know Minecraft %s yet" % v)
                versions.append(cf[("mc", v)])
            loader = LOADER_NAMES[j["loader"]]
            if ("modloader", loader) not in cf:
                raise Problem("CurseForge doesn't know the loader %s" % loader)
            versions.append(cf[("modloader", loader)])
            versions += [cf[("environment", e)] for e in ("Client", "Server") if ("environment", e) in cf]
            meta = {"changelog": text, "changelogType": "markdown", "displayName": j["title"],
                    "gameVersions": versions, "releaseType": channel}
            rel = [{"slug": n["curseforge"], "type": "requiredDependency"} for n in j["needs"] if n.get("curseforge")]
            if rel:
                meta["relations"] = {"projects": rel}
            body, kind = multipart("metadata", meta, f)
            call("%s/projects/%s/upload-file" % (CURSEFORGE, up["curseforge"]),
                 {"X-Api-Token": key("curseforge")}, body, kind)
            with open(str(folder / ".uploaded-curseforge.txt"), "a", encoding="utf-8", newline="\n") as log:
                log.write(j["file"] + "\n")
            j["curseforge"] = False
            record("curseforge", j, text, channel)
            job.log("CurseForge: %s" % j["file"])
            count += 1
            time.sleep(1)
    job.log("Upload finished: %d files" % count)
