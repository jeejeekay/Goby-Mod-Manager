"""Works out how a mod's folder is laid out: Minecraft versions, loader projects and where its art lives."""
import json
import re
from pathlib import Path

LOADERS = ("fabric", "forge", "neoforge", "quilt")
VERSION = re.compile(r"^\d+(\.\d+)+$")
ART = (".png", ".mcmeta")
RES = "src/main/resources"


def version_key(v):
    return tuple(int(x) for x in re.findall(r"\d+", v))


def properties(path):
    out = {}
    try:
        for line in Path(path).read_text(encoding="utf-8", errors="replace").splitlines():
            if "=" in line and not line.lstrip().startswith(("#", "!")):
                k, v = line.split("=", 1)
                out[k.strip()] = v.strip()
    except OSError:
        pass
    return out


def is_project(d):
    return (d / "build.gradle").is_file() or (d / "build.gradle.kts").is_file()


def loader_of(project):
    """The loader of a project whose folder isn't named after it."""
    res = project / RES
    if (res / "fabric.mod.json").is_file():
        return "fabric"
    if (res / "META-INF/neoforge.mods.toml").is_file():
        return "neoforge"
    text = ""
    for n in ("build.gradle", "build.gradle.kts"):
        try:
            text += (project / n).read_text(encoding="utf-8", errors="replace")
        except OSError:
            pass
    if re.search(r"net\.neoforged|neo_version", text):
        return "neoforge"
    if re.search(r"fabric-loom", text):
        return "fabric"
    return "forge"


def repos(mod_path):
    """[(minecraft version, folder)], oldest first. A mod without version folders is one entry."""
    mod_path = Path(mod_path)
    if not mod_path.is_dir():
        return []
    found = [(d.name, d) for d in mod_path.iterdir()
             if d.is_dir() and VERSION.match(d.name) and (is_project(d) or any((d / m).is_dir() for m in LOADERS))]
    if found:
        return sorted(found, key=lambda x: version_key(x[0]))
    if is_project(mod_path) or any(is_project(mod_path / m) for m in LOADERS):
        ver = ""
        for d in [mod_path] + [mod_path / m for m in LOADERS]:
            ver = ver or properties(d / "gradle.properties").get("minecraft_version", "")
        return [(ver or "single", mod_path)]
    return []


def modules(repo):
    """Folders inside a version that can hold art: common and each loader, or the version folder itself."""
    subs = [m for m in ("common",) + LOADERS if (repo / m).is_dir()]
    return subs if subs else ["."]


def loader_projects(repo):
    subs = [(m, repo / m) for m in LOADERS if is_project(repo / m)]
    if subs:
        return subs
    return [(loader_of(repo), repo)] if is_project(repo) else []


def namespaces(repo):
    count = {}
    for m in modules(repo):
        for t in (repo / m / RES / "assets").glob("*/textures"):
            n = sum(1 for f in t.rglob("*.png"))
            count[t.parent.name] = count.get(t.parent.name, 0) + n
    return count


def root_name(rel, mod_id):
    """A short name for a textures folder, given its path below src/main/resources."""
    parts = rel.split("/")
    if parts == ["assets", mod_id, "textures"]:
        return "textures"
    ns = parts[-2]
    before = [p for p in parts[:-3] if p not in ("resourcepacks",)]
    return "-".join(before + [ns])


def art_roots(module_dir, mod_id, extra=()):
    """[(name, folder, accepts)] for one module folder. accepts(rel) says whether a file is art."""
    out = []
    res = module_dir / RES
    seen = []
    if res.is_dir():
        for t in sorted(res.rglob("textures")):
            rel = t.relative_to(res).as_posix()
            if t.is_dir() and rel.count("/") >= 2 and rel.split("/")[-3] == "assets":
                out.append((root_name(rel, mod_id), t, lambda r: r.lower().endswith(ART)))
                seen.append(t)

        def loose(r, res=res):
            p = res / r
            return r.lower().endswith(".png") and not any(s in p.parents for s in seen)
        if any(loose(f.relative_to(res).as_posix()) for f in res.rglob("*.png")):
            out.append(("other-images", res, loose))
    for e in extra:
        d = module_dir / e["path"]
        if d.is_dir():
            kinds = tuple(e.get("types", [".json"]))
            out.append((e["name"], d, lambda r, kinds=kinds: r.lower().endswith(kinds)))
    return out


def detect(path):
    """A first profile for a folder the person adds."""
    path = Path(path)
    rs = repos(path)
    profile = {"name": path.name, "path": str(path)}
    if not rs:
        return profile, []
    newest = rs[-1][1]
    props = {}
    for m, d in loader_projects(newest):
        props.update(properties(d / "gradle.properties"))
    count = namespaces(newest)
    mod_id = props.get("mod_id") or (max(count, key=count.get) if count else "")
    for m in modules(newest):
        f = newest / m / RES / "fabric.mod.json"
        if f.is_file() and not mod_id:
            try:
                mod_id = json.loads(f.read_text(encoding="utf-8")).get("id", "")
            except ValueError:
                pass
    profile["mod_id"] = mod_id
    if props.get("mod_name"):
        profile["name"] = props["mod_name"]
    # An older upload script next to the jars may already know the project pages.
    for script in sorted((path / "jars").glob("*.ps1")):
        text = script.read_text(encoding="utf-8-sig", errors="replace")
        up = {}
        for key, var in (("modrinth", "ModrinthId"), ("curseforge", "CurseForgeId")):
            m = re.search(r"\$%s\s*=\s*'([^']+)'" % var, text)
            if m:
                up[key] = m.group(1)
        m = re.search(r"\$ModName\s*=\s*'([^']+)'", text)
        if m:
            profile["name"] = m.group(1)
        m = re.search(r"\$DependencySlugs\s*=\s*@\{([^}]*)\}", text)
        if m:
            up["pages"] = dict(re.findall(r"([\w-]+)\s*=\s*'([^']+)'", m.group(1)))
        if up:
            profile["upload"] = up
    return profile, rs
