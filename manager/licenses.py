"""The license every mod shows on Modrinth, and changing it there for one or more mods.

CurseForge's upload address can't change a project, so there it has to be picked on the site.
"""
import json
import re
import time
import urllib.error
import urllib.request
from pathlib import Path

from . import layout, publish, release
from .store import Problem, write_json

CUSTOM = "LicenseRef-"


def spdx(name):
    """What Modrinth takes as a license: an id from the SPDX list (MIT), or LicenseRef- and a name of one's own."""
    name = (name or "").strip()
    if not name:
        raise Problem("Write the name of the license first")
    if re.match(r"^[A-Za-z0-9.+-]+$", name):
        return name
    own = re.sub(r"[^A-Za-z0-9.]+", "-", name).strip("-.")
    if not own:
        raise Problem("The name of the license needs letters")
    return CUSTOM + own


def folder(profile):
    """The newest version's repository."""
    repos = layout.repos(profile["path"]) if Path(profile["path"]).is_dir() else []
    return release.root(repos[-1][1]) if repos else None


def text(profile):
    f = folder(profile)
    f = f and f / "LICENSE"
    return f.read_text(encoding="utf-8-sig") if f and f.is_file() else ""


def link(profile):
    """The LICENSE file on the first branch people see on GitHub, if the mod is there."""
    if profile.get("license_link"):
        return profile["license_link"]
    f = folder(profile)
    up = release.upstream(f) if f else None
    m = re.search(r"github\.com[:/]+([^/]+/[^/]+?)(?:\.git)?/?$", up["url"]) if up else None
    return "https://github.com/%s/blob/HEAD/LICENSE" % m.group(1) if m else ""


def view(store):
    """One row per mod, with what Modrinth says now."""
    def one(k):
        p = store.profile(k)
        ids = p.get("upload", {})
        row = {"key": k, "name": p["name"], "link": link(p), "curseforge": bool(ids.get("curseforge")), "text": text(p),
               "modrinth": "", "now": None, "problem": ""}
        try:
            row["modrinth"] = publish.project_id("modrinth", ids.get("modrinth"))
            if row["modrinth"]:
                l = publish.modrinth("/project/" + row["modrinth"]).get("license") or {}
                row["now"] = {"id": l.get("id") or "", "name": l.get("name") or l.get("id") or "", "link": l.get("url") or ""}
        except publish.Refused as e:
            hidden = e.code in (401, 403, 404)
            row["problem"] = ("Not public. Set the key to see it." if hidden and not publish.key("modrinth") else
                              "Modrinth shows no such project to this key." if hidden else str(e))
        except Problem as e:
            row["problem"] = str(e)
        return row
    return {"mods": list(release.each(store.keys(), one)), "last": store.settings().get("license", "")}


def opens(url):
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": publish.AGENT}), timeout=30):
            return True
    except (urllib.error.URLError, OSError, ValueError):
        return False


def change(store, job, name, keys):
    """Sets the license of these mods' Modrinth projects. One that doesn't work doesn't hold up the others."""
    new, failed = spdx(name), []
    for k in keys:
        job.check()
        p = store.profile(k)
        try:
            project = publish.project_id("modrinth", p.get("upload", {}).get("modrinth"))
            if not project:
                raise Problem("it has no Modrinth project id")
            url = link(p) if new.startswith(CUSTOM) else ""
            if new.startswith(CUSTOM) and not url:
                raise Problem("it isn't on GitHub, so there is no text to link to. Add license_link to its settings")
            if url and not opens(url):
                raise Problem("nobody can open %s. Is the LICENSE file pushed, and the repository public?" % url)
            publish.call(publish.MODRINTH + "/project/" + project, {"Authorization": publish.key("modrinth")},
                         json.dumps({"license_id": new, "license_url": url or None}).encode("utf-8"), "application/json", "PATCH")
            job.log("%s: %s%s" % (p["name"], new, url and "  " + url))
            time.sleep(0.3)
        except publish.Refused as e:
            failed.append(p["name"])
            job.log("%s: not changed. %s" % (p["name"], "The key needs Write projects, and has to belong to someone who may "
                                             "edit this project." if e.code in (401, 403, 404) else e))
        except Problem as e:
            failed.append(p["name"])
            job.log("%s: not changed, because %s" % (p["name"], e))
    write_json(store.dir / "settings.json", dict(store.settings(), license=name.strip()))
    if failed:
        raise Problem("Not changed: %s. The log says why." % ", ".join(failed))
