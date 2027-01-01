"""What was uploaded before, and with which notes.

Three sources, put together by file name:
- Modrinth itself: dates, notes and downloads of everything there. Kept in uploads.json, to show when it can't be reached.
- uploads.json: every upload the manager makes, also to CurseForge.
- jars/.uploaded-curseforge.txt: names only, of files sent there before the manager kept a record. CurseForge's upload
  address can't list a project's files.
"""
import calendar
import time

from . import publish
from .layout import version_key
from .release import JAR
from .store import Problem, read_json, write_json


def stored(folder):
    return read_json(folder / "uploads.json") or {"made": [], "modrinth": {}, "asked": None}


def record(folder, site, job, notes, channel):
    """Remembers one file that went up."""
    s = stored(folder)
    s["made"].append({"site": site, "file": job["file"], "version": job["version"], "loader": job["loader"],
                      "when": int(time.time()), "notes": notes, "channel": channel})
    write_json(folder / "uploads.json", s)


def seconds(date):
    try:
        return calendar.timegm(time.strptime(date[:19], "%Y-%m-%dT%H:%M:%S"))
    except (TypeError, ValueError):
        return None


def ask_modrinth(name):
    """{file name: what Modrinth says about it}"""
    try:
        found = publish.modrinth("/project/%s/version" % name)
    except publish.Refused as e:
        if e.code in (401, 403, 404) and not publish.key("modrinth"):
            raise Problem("Modrinth shows this project only with a key (it isn't public yet). Set the Modrinth key in the "
                          "Upload step.")
        raise
    out = {}
    for v in found:
        for f in v["files"]:
            out[f["filename"]] = {"version": v.get("version_number", ""), "loaders": v.get("loaders", []),
                                  "minecraft": v.get("game_versions", []), "when": seconds(v.get("date_published")),
                                  "notes": (v.get("changelog") or "").strip(), "channel": v.get("version_type", "release"),
                                  "downloads": v.get("downloads", 0)}
    return out


def view(folder, profile, ask=True):
    """{"problem", "asked", "updates": [{version, when, notes, channel, downloads, files}]}, newest version first."""
    s, problem = stored(folder), None
    sites = {k: publish.project_id(k, profile.get("upload", {}).get(k)) for k in ("modrinth", "curseforge")}
    if ask and sites["modrinth"]:
        try:
            s["modrinth"], s["asked"] = ask_modrinth(sites["modrinth"]), int(time.time())
            write_json(folder / "uploads.json", s)
        except Problem as e:
            problem = str(e)
    files = {}

    def file(name, version="", loader="", minecraft=()):
        if name not in files:
            m = JAR.match(name)
            label = m.group("mc") if m else ""
            files[name] = {"file": name, "version": m.group("ver") if m else version, "loader": m.group("loader") if m else loader,
                           "minecraft": label[2:] if label.startswith("mc") else label or ", ".join(minecraft),
                           "sites": {}, "notes": {}, "channel": "release", "downloads": None}
        return files[name]
    for name in sorted(publish.cf_done(profile) - {""}):
        file(name.strip())["sites"]["curseforge"] = None
    for m in s["made"]:
        f = file(m["file"], m["version"], m["loader"])
        f["sites"][m["site"]], f["notes"][m["site"]], f["channel"] = m["when"], m["notes"], m["channel"]
    for name, v in s["modrinth"].items():
        f = file(name, v["version"], ", ".join(v["loaders"]), v["minecraft"])
        f["sites"]["modrinth"], f["notes"]["modrinth"] = v["when"], v["notes"]
        f["channel"], f["downloads"] = v["channel"], v["downloads"]
    groups = {}
    for f in files.values():
        groups.setdefault(f["version"], []).append(f)
    out = []
    for version, fs in groups.items():
        fs.sort(key=lambda f: (version_key(f["minecraft"].split("-")[0].split(",")[0] or "0"), f["loader"]))
        whens = [w for f in fs for w in f["sites"].values() if w]
        notes = {}      # the same notes usually went with every file; say where if they didn't
        for f in fs:
            for n in dict.fromkeys(n for n in f["notes"].values() if n):
                notes.setdefault(n, []).append("%s %s" % (f["minecraft"], f["loader"]))
        counts = [f["downloads"] for f in fs if f["downloads"] is not None]
        out.append({"version": version, "when": min(whens, default=None), "until": max(whens, default=None),
                    "notes": [{"text": n, "files": w} for n, w in notes.items()],
                    "channels": sorted({f["channel"] for f in fs}), "downloads": sum(counts) if counts else None,
                    "files": [{k: f[k] for k in ("file", "loader", "minecraft", "sites", "downloads")} for f in fs]})
    out.sort(key=lambda u: (version_key(u["version"]) if u["version"][:1].isdigit() else (), u["when"] or 0), reverse=True)
    return {"problem": problem, "asked": s["asked"], "sites": {k: bool(v) for k, v in sites.items()}, "updates": out}
