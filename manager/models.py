"""Finds the model files a sprite is used by, and puts each together with its parents so the page can draw it.

Minecraft's own parent models and textures are read from the copies of the game that are already on this PC. None of
them are part of this repository.
"""
import json
import os
import re
import zipfile
from pathlib import Path

from . import layout
from .art import read
from .store import Problem

REF = re.compile(r"^[a-z0-9_.-]+:[a-z0-9_./-]+$")
FLAT = ("minecraft:builtin/generated", "minecraft:item/generated", "minecraft:item/handheld",
        "minecraft:item/handheld_rod")


def full(ref):
    return ref if ":" in ref else "minecraft:" + ref


def texture_ref(v):
    """A texture in a model is a name, or since 26.1 an object with the name in it."""
    return v.get("sprite", "") if isinstance(v, dict) else v if isinstance(v, str) else ""


class Game:
    """Reads from the Minecraft jar closest to a version."""
    opened = {}

    def __init__(self, profile, settings, version):
        want = layout.version_key(version) if layout.VERSION.match(version) else (99,)
        places = []
        for ver, repo in layout.repos(profile["path"]):
            for _, d in layout.loader_projects(repo):
                places += [(layout.version_key(ver), f) for f in (d / "build/moddev/artifacts").glob("*.jar")
                           if not f.name.endswith("-sources.jar")]
        roots = [Path(p) for p in settings.get("minecraft_folders", [])]
        if os.environ.get("APPDATA"):
            roots += [Path(os.environ["APPDATA"]) / n for n in (".minecraft/versions",
                                                               "PrismLauncher/libraries/com/mojang/minecraft")]
        roots += [Path.home() / ".minecraft/versions",
                  Path.home() / ".local/share/PrismLauncher/libraries/com/mojang/minecraft"]
        for r in roots:
            for d in r.iterdir() if r.is_dir() else []:
                if layout.VERSION.match(d.name):
                    places += [(layout.version_key(d.name), f) for f in d.glob("*.jar")]
        # The same version first, then the nearest older one, then the nearest newer one.
        places.sort(key=lambda p: (p[0] != want, p[0] > want, [-n for n in p[0]] if p[0] <= want else list(p[0])))
        self.jars = [f for _, f in places]

    def zip(self):
        for f in self.jars:
            key = str(f)
            if key not in self.opened:
                try:
                    z = zipfile.ZipFile(key)
                    self.opened[key] = z if "assets/minecraft/models/block/cube.json" in z.namelist() else None
                except (OSError, zipfile.BadZipFile):
                    self.opened[key] = None
            if self.opened[key]:
                return self.opened[key]
        return None

    def get(self, name):
        z = self.zip()
        try:
            return z.read(name) if z else None
        except KeyError:
            return None


class Models:
    """The models of one version of a mod."""

    def __init__(self, art, settings, version):
        self.art, self.version = art, version
        p = art.profile
        self.targets = {t: r for t, r in art.targets(p).items() if t.split("/")[0] == version}
        self.folders = []        # (namespace, folder of models)
        self.textures = []       # (namespace, folder of textures, target, root name)
        self.extra = [(d, t, root) for t, r in self.targets.items() for root, (d, _) in r.items()
                      if root in {e["name"] for e in p.get("extra_roots", [])}]
        repo = dict(layout.repos(p["path"]))[version]
        for m in layout.modules(repo):
            for res in ("src/main/resources", "src/generated/resources", "src/main/generated"):
                self.folders += [(d.parent.name, d) for d in sorted((repo / m / res / "assets").glob("*/models"))]
        for t, roots in self.targets.items():
            for root, (d, _) in roots.items():
                if d.name == "textures" and d.parent.parent.name == "assets":
                    # Overrides inside an optional resource pack come last.
                    self.textures.append((d.parent.name, d, t, root))
        self.textures.sort(key=lambda x: "resourcepacks" in x[1].parts)
        self.places = {(t, place): aid for aid, a in art.state["assets"].items() for t, place in a["places"].items()}
        self.game = Game(p, settings, version)
        self.cache = {}

    def load(self, data):
        try:
            v = json.loads(data.decode("utf-8-sig"))
            return v if isinstance(v, dict) else None
        except ValueError:
            return None

    def all(self):
        """{model name: file} of the mod's own models."""
        out = {}
        for ns, d in self.folders:
            for f in d.rglob("*.json"):
                out.setdefault("%s:%s" % (ns, f.relative_to(d).as_posix()[:-5]), f)
        return out

    def model(self, ref):
        ref = full(ref)
        if ref not in self.cache:
            ns, name = ref.split(":", 1)
            data = None
            for d, t, root in self.extra:      # shapes kept outside the resources folder, as edited in the manager
                rel = "%s/%s.json" % (root, name)
                aid = self.places.get((t, rel))
                data = data or (read(self.art.master / aid) if aid else None) or read(d / (name + ".json"))
            for n, d in self.folders:
                if n == ns:
                    data = data or read(d / (name + ".json"))
            data = data or self.game.get("assets/%s/models/%s.json" % (ns, name))
            self.cache[ref] = self.load(data) if data else None
        return self.cache[ref]

    def together(self, start, name):
        """One model with everything its parents give it, or a reason why it can't be shown."""
        textures, elements, m, seen, flat, missing = {}, None, start, set(), False, None
        while m is not None:
            for k, v in (m.get("textures") or {}).items():
                textures.setdefault(k, texture_ref(v))
            if elements is None and isinstance(m.get("elements"), list):
                elements = m["elements"]
            up = m.get("parent")
            if not isinstance(up, str):
                break
            up = full(up)
            if up in FLAT:
                flat = True
                break
            if up in seen:
                break
            seen.add(up)
            m = self.model(up)
            if m is None:
                missing = up

        def look(v):
            for _ in range(10):
                if not v.startswith("#"):
                    return full(v) if v else None
                v = textures.get(v[1:], "")
            return None
        found = {k: look(v) for k, v in textures.items()}
        out = {"name": name, "textures": {}, "missing": missing}
        if elements is not None:
            out["elements"] = elements
        elif flat:
            out["layers"] = [k for k in sorted(found) if re.match(r"layer\d+$", k)]
        out["textures"] = {k: self.picture(v) for k, v in found.items() if v}
        out["refs"] = found
        return out

    def picture(self, ref):
        """Where the page gets a texture: one of the manager's sprites, or a file it asks for by name."""
        ns, name = ref.split(":", 1)
        for n, d, t, root in self.textures:
            if n == ns:
                aid = self.places.get((t, "%s/%s.png" % (root, name)))
                if aid:
                    return {"id": aid}
        return {"ref": ref, "version": self.version}

    def texture(self, ref):
        ns, name = ref.split(":", 1)
        for n, d, _, _ in self.textures:
            if n == ns and read(d / (name + ".png")):
                return read(d / (name + ".png"))
        return self.game.get("assets/%s/textures/%s.png" % (ns, name))

    def names_of(self, aid):
        """What this version's models call a sprite."""
        out = set()
        for t, place in self.art.state["assets"].get(aid, {"places": {}})["places"].items():
            root, rel = place.split("/", 1)
            if t in self.targets and root in self.targets[t] and rel.endswith(".png"):
                d = self.targets[t][root][0]
                if d.name == "textures":
                    out.add("%s:%s" % (d.parent.name, rel[:-4]))
        return out


def views(art, settings, aid):
    """Every model that shows this asset, best match first, from the newest version that has any."""
    art.check(aid)
    a = art.state["assets"].get(aid)
    order = {v: i for i, (v, _) in enumerate(layout.repos(art.profile["path"]))}
    # A sprite that isn't exported yet has no places: look at it as part of nothing.
    versions = sorted({t.split("/")[0] for t in (a or {"places": {}})["places"]} & set(order), key=lambda v: -order[v])
    for v in versions:
        ms = Models(art, settings, v)
        if aid.endswith(".json"):
            m = ms.load(read(art.master / aid) or b"")
            if not m or "elements" not in m:
                return {"version": v, "models": []}
            return {"version": v, "models": [strip(ms.together(m, aid.rsplit("/", 1)[1][:-5]))]}
        names, found = ms.names_of(aid), []
        if not names:
            continue
        short = {n.rsplit("/", 1)[1] if "/" in n else n for n in names}
        for name, f in ms.all().items():
            text = read(f) or b""
            if not any(n.split(":", 1)[1].encode() in text for n in names):
                continue
            m = ms.model(name)
            whole = ms.together(m, name) if m else None
            used = {k for k, r in whole["refs"].items() if r in names} if whole else set()
            if not used or used == {"particle"}:
                continue
            found.append((name.rsplit("/", 1)[-1] not in short, "elements" not in whole, len(whole["refs"]), name, whole))
        if found:
            found.sort(key=lambda x: x[:4])
            return {"version": v, "models": [strip(x[4]) for x in found[:24]]}
    return {"version": versions[0] if versions else None, "models": []}


def strip(m):
    m.pop("refs", None)
    return m


def texture(art, settings, version, ref):
    if not REF.match(ref) or ".." in ref:
        raise Problem("Not a texture: %r" % ref)
    if version not in {v for v, _ in layout.repos(art.profile["path"])}:
        raise Problem("No such version")
    return Models(art, settings, version).texture(ref)
