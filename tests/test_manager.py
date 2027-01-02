"""Runs the whole thing on made-up mods, git remotes and upload sites. python -m unittest discover tests"""
import http.client
import http.server
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import zipfile
import zlib
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from manager import github, lang, layout, licenses, models, pixels, publish, recordings, release, server, store, uploads, version  # noqa: E402
from manager.art import Art  # noqa: E402

RES = "src/main/resources/"
os.environ.update(GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.com", GIT_COMMITTER_NAME="t",
                  GIT_COMMITTER_EMAIL="t@example.com")


def png(color, size=4):
    return pixels.encode(size, size, [color] * (size * size))


RED, BLUE, GREEN, GREY = [png(c) for c in ((200, 0, 0, 255), (0, 0, 200, 255), (0, 200, 0, 255), (99, 99, 99, 255))]


def put(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data if isinstance(data, bytes) else data.encode())


def sh(*a, cwd=None):
    return subprocess.run(a, cwd=str(cwd) if cwd else None, check=True, capture_output=True).stdout.decode()


GRADLEW = """#!/bin/sh
echo "java $JAVA_HOME args $*"
if [ -f break ]; then echo "src/Thing.java:3: error: cannot find symbol"; echo "FAILURE: Build failed"; exit 1; fi
mkdir -p build/libs; cp made.jar build/libs/%s
"""


class Quiet:
    def __init__(self):
        self.lines, self.report, self.results = [], None, []
    log = lambda self, l="": self.lines.append(str(l))
    mark = lambda self: len(self.lines)
    since = lambda self, n: self.lines[n:]
    check = lambda self: None

    def run(self, cmd, cwd, env=None, check=True, log=None):
        r = subprocess.run(cmd, cwd=str(cwd), env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        for l in r.stdout.decode().splitlines():
            (log or self.log)(l)
        if check and r.returncode:
            raise store.Problem("failed")
        return r.returncode


class ManagerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.t = Path(self.tmp.name).resolve()
        self.mod = self.t / "mods" / "Demo"
        self.store = store.Store(self.t / "data")
        jdks = self.t / "jdks"
        for v in (17, 21, 25):
            put(jdks / ("j%d" % v) / "release", 'JAVA_VERSION="%d.900.1"\n' % v)
            put(jdks / ("j%d" % v) / "bin" / "javac", "")
            put(jdks / ("j%d" % v) / "bin" / "javac.exe", "")
        store.write_json(self.store.dir / "settings.json", {"java_folders": [str(jdks)]})
        self.version("1.20.1", "forge", {"item/a.png": RED, "models/armor/x_layer_1.png": GREY, "item/v.png": GREEN})
        self.version("1.21.11", "neoforge", {"item/a.png": RED, "entity/equipment/humanoid/x.png": GREY,
                                             "item/v.png": BLUE})
        self.profile = {"name": "Demo", "path": str(self.mod), "mod_id": "demo"}
        self.store.save_profile("Demo", self.profile)
        self.art = Art(self.store, "Demo")
        self.job = Quiet()

    def tearDown(self):
        for jar in models.Game.opened.values():     # Windows doesn't delete files that are open
            if jar:
                jar.close()
        models.Game.opened.clear()
        self.tmp.cleanup()

    def version(self, v, loader, files):
        origin = self.t / "origin" / (v + ".git")
        sh("git", "init", "-q", "--bare", str(origin))
        d = self.mod / v
        for l in (loader, "fabric"):
            p = d / l
            for rel, data in files.items():
                put(p / RES / "assets/demo/textures" / rel, data)
            put(p / "build.gradle", "")
            put(p / "gradle.properties", "mod_version=1.2.0\nmod_id=demo\nminecraft_version=%s\n" % v)
            put(p / "gradlew", GRADLEW % "demo-1.2.0.jar")
            with zipfile.ZipFile(str(p / "made.jar"), "w") as z:
                if l == "fabric":
                    z.writestr("fabric.mod.json", json.dumps({"version": "1.2.0", "depends": {
                        "minecraft": "~" + v, "fabric-api": "*", "helper": "*", "java": ">=17"}}))
                else:
                    z.writestr("META-INF/mods.toml", '[[dependencies.demo]]\nmodId="minecraft"\nmandatory=true\n'
                                                     'versionRange="[%s]"\n[[dependencies.demo]]\nmodId="helper"\n'
                                                     'mandatory=true\n' % v)
        put(d / ".gitignore", "build/\n")
        sh("git", "init", "-q", "-b", "mc/" + v, cwd=d)
        sh("git", "add", "-A", cwd=d)
        sh("git", "commit", "-qm", "start", cwd=d)
        sh("git", "remote", "add", "origin", str(origin), cwd=d)
        sh("git", "push", "-q", "-u", "origin", "HEAD", cwd=d)

    def tex(self, v, loader, rel):
        return self.mod / v / loader / RES / "assets/demo/textures" / rel

    def edit(self, aid, data, art=None):
        f = (art or self.art).master / aid
        put(f, data)
        os.utime(str(f), (time.time() - 5, time.time() - 5 + len(data) % 3))

    def elsewhere(self, v, rel, data, message="theirs"):
        """Someone else pushes a change."""
        d = self.t / "other" / v
        if not d.exists():
            sh("git", "clone", "-q", "-b", "mc/" + v, str(self.t / "origin" / (v + ".git")), str(d))
        sh("git", "pull", "-q", cwd=d)
        put(d / rel, data)
        sh("git", "add", "-A", cwd=d)
        sh("git", "commit", "-qm", message, cwd=d)
        sh("git", "push", "-q", cwd=d)

    # ---- texts ----
    LANG = RES + "assets/demo/lang/"

    def texts(self):
        """Two versions written differently, one entry only in the old one, and a second language in one of them."""
        old = '{\n  "item.demo.a": "Gem",\n  "itemGroup.demo": "Demo",\n\n  "item.demo.b": "Caf\\u00e9"\n}'
        new = '{\r\n\t"item.demo.a" : "Gem",\r\n\t"item.demo.b" : "Caf\u00e9"\r\n}\r\n'
        for v, l, text in (("1.20.1", "forge", old), ("1.20.1", "fabric", old), ("1.21.11", "neoforge", new), ("1.21.11", "fabric", new)):
            put(self.mod / v / l / self.LANG / "en_us.json", text.encode())
            put(self.mod / v / l / self.LANG / "sv_se.json", b'{\n  "item.demo.a": "Sten"\n}\n')
        for v in ("1.20.1", "1.21.11"):
            sh("git", "add", "-A", cwd=self.mod / v)
            sh("git", "commit", "-qm", "texts", cwd=self.mod / v)
            sh("git", "push", "-q", cwd=self.mod / v)
        self.art.lang.sync(self.job.log)
        return old, new

    def text(self, v, l, name="en_us"):
        return (self.mod / v / l / self.LANG / (name + ".json")).read_bytes().decode()

    def test_texts_keep_each_files_own_way(self):
        old, new = self.texts()
        t = self.art.lang
        self.assertEqual(t.export(self.job.log), 0)
        t.set("demo/en_us.json", "item.demo.a", 'Big "gem"')
        t.set("demo/en_us.json", "item.demo.c", "Third", after="item.demo.a")
        self.assertEqual(t.stamp()["changes"], 2)
        self.assertEqual(self.text("1.20.1", "forge"), old)        # nothing happens before the export
        self.assertEqual(t.export(self.job.log), 4)
        self.assertEqual(self.text("1.20.1", "fabric"), old.replace('"Gem",', '"Big \\"gem\\"",\n  "item.demo.c": "Third",'))
        self.assertEqual(self.text("1.21.11", "fabric"), new.replace('"Gem",', '"Big \\"gem\\"",\r\n\t"item.demo.c" : "Third",'))
        self.assertEqual((t.stamp()["changes"], t.export(self.job.log)), (0, 0))
        t.everywhere("demo/en_us.json", "itemGroup.demo", True)
        t.remove("demo", "item.demo.a")
        t.set("demo/en_us.json", "item.demo.b", "x")
        t.back("demo/en_us.json", "item.demo.b")
        t.export(self.job.log)
        self.assertEqual(json.loads(self.text("1.21.11", "neoforge")), {"item.demo.c": "Third", "itemGroup.demo": "Demo", "item.demo.b": "Caf\u00e9"})
        self.assertEqual(json.loads(self.text("1.21.11", "neoforge", "sv_se")), {})
        first = next(v["hash"] for v in self.art.versions("lang/demo/en_us.json") if b'"Gem"' in self.art.old("lang/demo/en_us.json", v["hash"]))
        t.restore("demo/en_us.json", first)
        self.assertEqual(json.loads((t.master / "demo/en_us.json").read_text("utf-8"))["item.demo.a"], "Gem")

    def test_texts_languages(self):
        self.texts()
        t = self.art.lang
        t.set("demo/sv_se.json", "itemGroup.demo", "Prov")         # goes where the English one is
        t.add("demo", "pt-BR")
        t.set("demo/pt_br.json", "item.demo.a", "Gema")
        t.export(self.job.log)
        self.assertIn("Prov", self.text("1.20.1", "forge", "sv_se"))
        self.assertNotIn("Prov", self.text("1.21.11", "fabric", "sv_se"))
        self.assertEqual(self.text("1.21.11", "fabric", "pt_br"), '{\n  "item.demo.a": "Gema"\n}\n')
        with self.assertRaises(store.Problem):
            t.add("demo", "../x")
        self.assertEqual({r["label"]: len(r["art"]) for r in release.commit_plan(self.art)}, {"1.20.1": 4, "1.21.11": 2})

    def test_texts_that_differ_in_a_version(self):
        self.texts()
        for l in ("forge", "fabric"):
            f = self.mod / "1.20.1" / l / self.LANG / "en_us.json"
            f.write_bytes(f.read_bytes().replace(b'"Gem"', b'"Old gem"'))
        t = self.art.lang
        t.sync()
        self.assertEqual(json.loads((t.master / "only-1.20.1/demo/en_us.json").read_text("utf-8")), {"item.demo.a": "Old gem"})
        self.assertEqual(t.stamp()["changes"], 0)
        t.set("demo/en_us.json", "item.demo.a", "Jewel")
        t.export()
        self.assertIn('"Old gem"', self.text("1.20.1", "forge"))
        self.assertIn('"Jewel"', self.text("1.21.11", "fabric"))
        t.everywhere("demo/en_us.json", "item.demo.a", False)
        t.export()
        self.assertIn('"Jewel"', self.text("1.20.1", "forge"))
        self.assertFalse((t.master / "only-1.20.1/demo/en_us.json").exists())

    def test_texts_meet_a_pull(self):
        old, new = self.texts()
        t = self.art.lang
        self.art.import_art()
        t.set("demo/en_us.json", "item.demo.a", "Mine")
        t.export()                                                  # exported, not committed
        self.elsewhere("1.20.1", "forge/" + self.LANG + "en_us.json", old.replace("Demo", "Theirs too"))
        release.update(self.art, self.job)
        self.assertNotIn("Mine", self.text("1.20.1", "forge"))
        t.export()
        self.assertEqual(json.loads(self.text("1.20.1", "forge")), {"item.demo.a": "Mine", "itemGroup.demo": "Theirs too", "item.demo.b": "Caf\u00e9"})
        release.commit(self.art, self.job, "texts")
        t.set("demo/en_us.json", "item.demo.b", "Mine as well")
        self.elsewhere("1.21.11", "fabric/" + self.LANG + "en_us.json", new.replace("Caf\u00e9", "Bar").replace("Gem", "Mine"))
        release.update(self.art, self.job)
        self.assertEqual([(c["key"], c["text"], c["targets"]) for c in t.view()["conflicts"]], [("item.demo.b", "Bar", ["1.21.11/fabric"])])
        with self.assertRaises(store.Problem):
            t.export()
        t.settle("demo/en_us.json", "item.demo.b", "Bar", False)
        t.export()
        self.assertIn("Mine as well", self.text("1.21.11", "fabric"))
        self.assertIn("Mine as well", self.text("1.20.1", "fabric"))

    def test_texts_mistakes_are_named(self):
        self.texts()
        put(self.art.lang.master / "demo/en_us.json", b'{\n  "a": "x",\n  "b" "y"\n}')
        with self.assertRaisesRegex(store.Problem, "line 3"):
            self.art.lang.export()
        for bad in (b'{"a": "x",}', b'{"a": "x"', b'["a"]', b'{"a": "x" "b": "y"}', b"\xff"):
            with self.assertRaises(ValueError):
                lang.entries(bad)
        self.assertEqual(lang.change(b"{}", {"a": "1"}), b'{\n  "a": "1"\n}')
        self.assertEqual(lang.change(b'{"a":[1, 2],"b":"x"}', {"a": "\0[1, 2]", "b": "y"}), b'{"a":[1, 2],"b":"y"}')

    # ---- version numbers ----
    def number(self, v, l):
        return re.search("mod_version=(.*)", (self.mod / v / l / "gradle.properties").read_text()).group(1)

    def test_version_numbers(self):
        for now, fix, addition, big in (("1.7", "1.7.1", "1.8", "2.0"), ("1.10.3", "1.10.4", "1.11.0", "2.0.0")):
            self.assertEqual(version.following(now), {"fix": fix, "addition": addition, "big": big})
        src = self.art.dir / "branches/source"
        put(src / "versions.json", '{\n  "mod": {"mod_version": "1.2.0", "x": "1.2.0"}\n}\n')
        for a in (["init", "-q"], ["add", "-A"], ["commit", "-qm", "start"]):
            sh("git", *a, cwd=src)
        self.store.save_profile("Demo", dict(self.profile, extra_branches=[{"branch": "source"}]))
        props = self.mod / "1.20.1/forge/gradle.properties"
        before = b"# mod_version is below\r\nmod_version = 1.2.0  # keep\r\nminecraft_version=1.20.1\r\n"
        props.write_bytes(before)
        sh("git", "commit", "-qam", "written differently", cwd=self.mod / "1.20.1")
        version.put(self.art, "1.2.1", None, self.job.log)
        self.assertEqual(props.read_bytes(), before.replace(b"1.2.0", b"1.2.1"))
        self.assertEqual(json.loads((src / "versions.json").read_text())["mod"], {"mod_version": "1.2.1", "x": "1.2.0"})
        v = version.view(self.art)
        self.assertEqual((len(v["places"]), {p["number"] for p in v["places"]}), (5, {"1.2.1"}))
        self.assertEqual(v["next"]["fix"], "1.2.1")                  # not committed yet, so it isn't counted up twice
        for bad in ("", "2", "1.2-beta", "1.2 .3", "v1.3"):
            with self.assertRaises(store.Problem):
                version.put(self.art, bad)

    def test_version_in_some_and_a_pull(self):
        version.put(self.art, "1.3.0", ["1.21.11"], self.job.log)
        self.assertEqual((self.number("1.20.1", "forge"), self.number("1.21.11", "fabric")), ("1.2.0", "1.3.0"))
        theirs = (self.mod / "1.21.11/fabric/gradle.properties").read_text().replace("1.3.0", "1.2.0")
        self.elsewhere("1.21.11", "fabric/gradle.properties", theirs + "helper_version=2\n")
        release.update(self.art, self.job)
        self.assertEqual(self.number("1.21.11", "fabric"), "1.3.0")
        self.assertIn("helper_version=2", (self.mod / "1.21.11/fabric/gradle.properties").read_text())
        release.commit(self.art, self.job, "Version 1.3.0")
        with self.assertRaisesRegex(store.Problem, "already at 1.3.0"):
            version.put(self.art, "1.2.1")
        self.assertEqual(self.number("1.20.1", "forge"), "1.2.0")    # refused before anything was written
        version.put(self.art, version.view(self.art)["highest"])
        self.assertEqual(self.number("1.20.1", "forge"), "1.3.0")

    # ---- GitHub ----
    def hub(self):
        self.art.import_art(lambda *_: None)
        return github.Github(self.art)

    def rows(self, hub):
        return {r["id"].split("/")[-1]: (r["kind"], len(r["targets"])) for r in hub.view(self.art.listing())["rows"]}

    def on_github(self, v, rel):
        return subprocess.run(["git", "--git-dir", str(self.t / "origin" / (v + ".git")), "show", "mc/%s:%s" % (v, rel)], capture_output=True).stdout

    def test_pull_compare_push(self):
        hub, tex = self.hub(), RES + "assets/demo/textures/item/"
        self.edit("textures/item/a.png", BLUE)
        for l in ("neoforge", "fabric"):                             # someone pushes without a word
            self.elsewhere("1.21.11", l + "/" + tex + "v.png", GREY)
            self.elsewhere("1.21.11", l + "/" + tex + "fresh.png", RED)
        hub.pull(self.job)
        self.assertEqual(self.rows(hub), {"a.png": ("send", 4), "v.png": ("newer", 2)})
        self.assertEqual(hub.view(self.art.listing())["arrived"], ["textures/item/fresh.png"])
        with self.assertRaisesRegex(store.Problem, "Choose which to keep"):
            hub.push(self.job, "")
        row, = hub.undecided()
        self.assertEqual(row["title"], "theirs")
        self.assertLessEqual(row["mine_date"], row["date"])
        self.assertEqual(self.art.old(row["id"], row["hash"]), GREY)  # both can be shown
        hub.settle(row["id"], row["hash"], True)
        self.assertEqual((self.art.master / "textures/item/v.png").read_bytes(), GREY)
        self.assertEqual(self.art.outside(), {})
        put(self.mod / "1.21.11/fabric/build.gradle", "// not finished")
        hub.push(self.job, "")
        self.assertEqual(self.rows(hub), {})
        for v, l in (("1.20.1", "forge"), ("1.21.11", "fabric")):
            self.assertEqual(self.on_github(v, l + "/" + tex + "a.png"), BLUE)
        self.assertEqual(self.on_github("1.21.11", "fabric/build.gradle"), b"")
        self.assertIn("Update textures", sh("git", "log", "-1", "--format=%B", cwd=self.mod / "1.20.1"))

    def test_both_changed_and_keep_mine(self):
        hub, tex = self.hub(), RES + "assets/demo/textures/item/a.png"
        hub.pull(self.job)
        self.assertEqual(self.rows(hub), {})
        self.edit("textures/item/a.png", BLUE)
        self.elsewhere("1.21.11", "fabric/" + tex, GREY)
        put(self.mod / "1.21.11/fabric/src/New.java", b"mine")        # in the way: this version can't be pulled
        self.elsewhere("1.21.11", "fabric/src/New.java", b"theirs")
        with self.assertRaises(store.Problem):
            hub.pull(self.job)
        self.assertEqual(self.rows(hub), {"a.png": ("both", 1)})      # compared all the same
        hub.settle_all("both", False)
        self.assertEqual(self.rows(hub), {"a.png": ("send", 4)})
        (self.mod / "1.21.11/fabric/src/New.java").unlink()
        hub.pull(self.job)
        self.assertEqual((self.rows(hub), self.art.outside()), ({"a.png": ("send", 4)}, {}))
        hub.push(self.job, "Blue")
        self.assertEqual(self.on_github("1.21.11", "fabric/" + tex), BLUE)
        self.art.restore("textures/item/a.png", [v["hash"] for v in self.art.versions("textures/item/a.png") if self.art.old("textures/item/a.png", v["hash"]) == RED][0])
        self.assertEqual(self.rows(hub), {"a.png": ("send", 4)})      # an old one brought back here isn't "newer there"

    def test_github_is_asked_once(self):
        """All versions in one repo, as worktrees or as clones: one question, and only what changed is fetched."""
        everyone, mod = self.t / "one.git", self.t / "One"
        sh("git", "init", "-q", "--bare", str(everyone))
        for v in ("1.20.1", "1.21.11"):
            sh("git", "push", "-q", str(everyone), "HEAD", cwd=self.mod / v)
        sh("git", "clone", "-q", "-b", "mc/1.20.1", str(everyone), str(mod / "1.20.1"))
        sh("git", "worktree", "add", "-q", "--track", "-b", "mc/1.21.11", str(mod / "1.21.11"), "origin/mc/1.21.11", cwd=mod / "1.20.1")
        self.store.save_profile("One", dict(self.profile, name="One", path=str(mod)))
        a = Art(self.store, "One")
        a.import_art(lambda *_: None)
        hub, tex = github.Github(a), RES + "assets/demo/textures/item/a.png"
        self.assertEqual(release.head(mod / "1.21.11"), sh("git", "rev-parse", "HEAD", cwd=mod / "1.21.11").strip())
        asked, real = [], release.git

        def git(repo, *args, **kw):
            if args[0] in ("fetch", "ls-remote", "push"):
                asked.append(args[0])
                if fail and args[0] == "ls-remote":
                    raise store.Problem("Failed to connect to the site")
            return real(repo, *args, **kw)
        fail = False
        with mock.patch.object(release, "git", git), mock.patch.object(release.time, "sleep"):
            hub.pull(self.job)
            self.assertEqual(asked, ["ls-remote"])
            (a.master / "textures/item/a.png").write_bytes(BLUE)
            asked.clear()
            hub.push(self.job, "Blue")
            self.assertEqual(asked, ["ls-remote", "push"])
            for v, l in (("1.20.1", "forge"), ("1.21.11", "fabric")):
                self.assertEqual(subprocess.run(["git", "--git-dir", str(everyone), "show", "mc/%s:%s/%s" % (v, l, tex)], capture_output=True).stdout, BLUE)
            fail = True
            asked.clear()
            with self.assertRaisesRegex(store.Problem, "1.20.1, 1.21.11: Failed"):
                hub.pull(self.job)
            self.assertEqual(asked, ["ls-remote"] * 2)                # tried once more, not once per version

    def test_same_picture_saved_by_another_program(self):
        def again(data):                                              # the same pixels in another file
            size = 4
            raw = b"".join(b"\0" + data * size for _ in range(size))
            part = lambda kind, body: len(body).to_bytes(4, "big") + kind + body + zlib.crc32(kind + body).to_bytes(4, "big")
            return b"\x89PNG\r\n\x1a\n" + part(b"IHDR", bytes([0, 0, 0, size, 0, 0, 0, size, 8, 6, 0, 0, 0])) + \
                part(b"tEXt", b"Comment\0again") + part(b"IDAT", zlib.compress(raw)) + part(b"IEND", b"")
        hub = self.hub()
        self.edit("textures/item/a.png", again(bytes((200, 0, 0, 255))))
        hub.pull(self.job)
        self.assertEqual(self.rows(hub), {})
        self.elsewhere("1.21.11", "fabric/" + RES + "assets/demo/textures/item/a.png", GREY)
        hub.pull(self.job)
        self.assertEqual(self.rows(hub), {"a.png": ("newer", 1)})     # only saved again here, so nothing of mine is lost

    def test_export_doesnt_undo_a_pull_made_elsewhere(self):
        """Another program pulls new art into the folder. Before, the export wrote the old art over it."""
        for looked in (False, True):
            hub = self.hub()
            if looked:
                hub.pull(self.job)
            new = GREEN if looked else GREY
            self.elsewhere("1.21.11", "fabric/" + RES + "assets/demo/textures/item/a.png", new)
            if looked:
                sh("git", "fetch", "-q", cwd=self.mod / "1.21.11")
                hub.refresh()
            sh("git", "pull", "-q", cwd=self.mod / "1.21.11")
            with self.assertRaises(store.Problem):
                self.art.export(lambda *_: None)
            self.assertEqual(self.tex("1.21.11", "fabric", "item/a.png").read_bytes(), new)
            aid, = self.art.outside()
            self.art.settle(aid, next(iter(self.art.outside()[aid])), True)
            hub.push(self.job, "")
        self.edit("textures/item/a.png", BLUE)                        # a copy that git puts back isn't new
        self.art.export(lambda *_: None)
        sh("git", "checkout", "-q", "HEAD", "--", ".", cwd=self.mod / "1.21.11")
        self.assertEqual(self.art.outside(), {})

    # ---- layout ----
    def test_detect(self):
        p, rs = layout.detect(self.mod)
        self.assertEqual((p["mod_id"], [v for v, _ in rs]), ("demo", ["1.20.1", "1.21.11"]))

    def test_java(self):
        for v, j in {"1.18.2": 17, "1.20.4": 17, "1.20.5": 21, "1.21.11": 21, "26.1": 25, "1.17.1": 16}.items():
            self.assertEqual(release.java_for({}, v, "fabric"), j, v)
        self.assertEqual(release.java_for({"java": {"1.21.11/fabric": 25}}, "1.21.11", "fabric"), 25)

    # ---- art ----
    def test_import_links_and_variants(self):
        r = self.art.import_art(lambda *_: None)
        a = self.art.state["assets"]
        armor = a["textures/entity/equipment/humanoid/x.png"]["places"]
        self.assertEqual(armor["1.20.1/forge"], "textures/models/armor/x_layer_1.png")
        self.assertEqual(len(armor), 4)
        self.assertEqual(r["variants"], 1)
        self.assertEqual(len(a["textures/item/v.png"]["places"]), 2)
        self.assertEqual(len(a["only-1.20.1/textures/item/v.png"]["places"]), 2)
        self.assertEqual(self.art.look(), [])
        self.assertEqual(self.art.outside(), {})
        self.assertEqual(self.art.export(lambda *_: None), 0)
        self.assertEqual(self.art.import_art(lambda *_: None)["added"], 0)

    def test_edit_export_restore(self):
        self.art.import_art(lambda *_: None)
        self.edit("textures/entity/equipment/humanoid/x.png", BLUE)
        self.edit("textures/item/new.png", GREEN)
        self.edit("textures/item/a.xcf", b"work file")
        self.edit("textures/item/a.png", RED[:-6])   # half saved
        self.assertEqual([(c["id"], c["kind"]) for c in self.art.look()],
                         [("textures/entity/equipment/humanoid/x.png", "changed"), ("textures/item/new.png", "new")])
        self.assertEqual(self.tex("1.20.1", "forge", "models/armor/x_layer_1.png").read_bytes(), GREY)
        self.edit("textures/item/a.png", RED)
        self.art.export(lambda *_: None)
        self.assertEqual(self.tex("1.20.1", "forge", "models/armor/x_layer_1.png").read_bytes(), BLUE)
        self.assertEqual(self.tex("1.21.11", "fabric", "entity/equipment/humanoid/x.png").read_bytes(), BLUE)
        self.assertEqual(self.tex("1.20.1", "fabric", "item/new.png").read_bytes(), GREEN)
        self.assertFalse(self.tex("1.20.1", "fabric", "item/a.xcf").exists())
        self.assertEqual(self.art.look(), [])
        old = self.art.versions("textures/entity/equipment/humanoid/x.png")
        self.assertEqual(len(old), 2)
        first = [v for v in old if self.art.old("textures/entity/equipment/humanoid/x.png", v["hash"]) == GREY]
        self.art.restore("textures/entity/equipment/humanoid/x.png", first[0]["hash"])
        self.assertEqual((self.art.master / "textures/entity/equipment/humanoid/x.png").read_bytes(), GREY)

    def test_folder_beside_versions(self):
        put(self.mod / "textures/item/a.png", BLUE)   # drawn over every version by an older script
        self.art.import_art(lambda *_: None)
        self.assertEqual((self.art.master / "textures/item/a.png").read_bytes(), BLUE)
        self.art.export(lambda *_: None)
        self.assertEqual(self.tex("1.20.1", "forge", "item/a.png").read_bytes(), BLUE)
        self.edit("textures/item/a.png", GREEN)
        self.art.export(lambda *_: None)
        self.assertEqual((self.mod / "textures/item/a.png").read_bytes(), GREEN)

    def test_outside_edit_is_not_overwritten(self):
        self.art.import_art(lambda *_: None)
        put(self.tex("1.20.1", "forge", "item/a.png"), GREEN)
        self.edit("textures/item/a.png", BLUE)
        with self.assertRaises(store.Problem):
            self.art.export(lambda *_: None)
        (h, ts), = self.art.outside()["textures/item/a.png"].items()
        self.assertEqual(ts, ["1.20.1/forge"])
        self.art.settle("textures/item/a.png", h, True)
        self.art.export(lambda *_: None)
        self.assertEqual(self.tex("1.21.11", "fabric", "item/a.png").read_bytes(), GREEN)

    def test_shine(self):
        self.profile["shine"] = [{"match": ["textures/item/a.png"], "output": "{name}_glow_{n}", "still": "{name}_glow",
                                  "frames": 3, "overlay": True, "cut": 0, "colors": ["#ffffff"] * 3}]
        self.store.save_profile("Demo", self.profile)
        put(self.tex("1.20.1", "forge", "item/a_glow_0.png"), GREY)
        self.art.import_art(lambda *_: None)
        self.assertNotIn("textures/item/a_glow_0.png", self.art.state["assets"])
        self.edit("textures/item/a.png", BLUE)
        self.art.export(lambda *_: None)
        self.assertTrue(self.tex("1.21.11", "neoforge", "item/a_glow_2.png").is_file())
        self.assertNotEqual(self.tex("1.20.1", "forge", "item/a_glow_0.png").read_bytes(), GREY)

    def test_split(self):
        self.art.import_art(lambda *_: None)
        self.art.split("textures/entity/equipment/humanoid/x.png", "textures/models/armor/x_layer_1.png")
        self.edit("textures/entity/equipment/humanoid/x.png", BLUE)
        self.art.export(lambda *_: None)
        self.assertEqual(self.tex("1.20.1", "forge", "models/armor/x_layer_1.png").read_bytes(), GREY)

    def test_paths_stay_inside(self):
        for bad in ("../x.png", "a/../../x.png", "/etc/x.png", "C:/x.png", "a\\b.png", ""):
            with self.assertRaises(store.Problem):
                self.art.check(bad)
        with self.assertRaises(store.Problem):
            self.store.mod_dir("../x")
        with self.assertRaises(store.Problem):
            store.Store(store.REPO / "data")

    # ---- models ----
    def test_models(self):
        a = self.mod / "1.21.11/fabric" / RES / "assets/demo/models"
        put(a / "item/a.json", '{"parent": "minecraft:item/handheld", "textures": {"layer0": "demo:item/a"}}')
        put(a / "block/shape.json", '{"parent": "block/cube", "textures": {"all": "#skin", "up": "minecraft:block/dirt"}}')
        put(a / "block/v.json", '{"parent": "demo:block/shape", "textures": {"skin": {"sprite": "demo:item/v"}}}')
        put(a / "block/lost.json", '{"parent": "other:block/thing", "textures": {"all": "demo:item/v"}}')
        put(a / "block/dust.json", '{"textures": {"particle": "demo:item/v"}}')
        games = self.t / "games"
        for v, mark in (("1.20.1", "old"), ("1.21.11", "right"), ("26.3", "new")):
            (games / v).mkdir(parents=True)
            with zipfile.ZipFile(str(games / v / "client.jar"), "w") as z:
                z.writestr("assets/minecraft/models/block/cube.json", json.dumps({"elements": [{"mark": mark}]}))
                z.writestr("assets/minecraft/textures/block/dirt.png", GREY)
        settings = {"minecraft_folders": [str(games)]}
        self.art.import_art(lambda *_: None)
        got = models.views(self.art, settings, "textures/item/a.png")
        self.assertEqual((got["version"], got["models"][0]["layers"]), ("1.21.11", ["layer0"]))
        self.assertEqual(got["models"][0]["textures"]["layer0"], {"id": "textures/item/a.png"})
        first, second = models.views(self.art, settings, "textures/item/v.png")["models"]
        self.assertEqual((first["name"], first["elements"]), ("demo:block/v", [{"mark": "right"}]))
        self.assertEqual(first["textures"]["all"], {"id": "textures/item/v.png"})
        self.assertEqual(first["textures"]["up"], {"ref": "minecraft:block/dirt", "version": "1.21.11"})
        self.assertEqual(second["missing"], "other:block/thing")
        self.assertEqual(models.texture(self.art, settings, "1.21.11", "minecraft:block/dirt"), GREY)
        for bad in ("minecraft:../../x", "C:/x", "x"):
            with self.assertRaises(store.Problem):
                models.texture(self.art, settings, "1.21.11", bad)

    # ---- git ----
    def test_update_commit_push(self):
        self.art.import_art(lambda *_: None)
        self.edit("textures/item/a.png", BLUE)
        self.art.export(lambda *_: None)
        path = "fabric/" + RES + "assets/demo/textures/item/a.png"
        self.elsewhere("1.20.1", path, GREEN)
        self.elsewhere("1.21.11", "fabric/src/New.java", b"class New {}")
        release.update(self.art, self.job)
        self.assertEqual(self.tex("1.21.11", "fabric", "item/a.png").read_bytes(), BLUE)   # not touched
        self.assertEqual(list(self.art.outside()), ["textures/item/a.png"])
        h, = self.art.outside()["textures/item/a.png"]
        self.art.settle("textures/item/a.png", h, False)
        self.art.export(lambda *_: None)
        self.assertEqual(self.tex("1.20.1", "fabric", "item/a.png").read_bytes(), BLUE)
        put(self.mod / "1.20.1/fabric/libs/other.jar", b"x")
        put(self.mod / "1.20.1/notes.txt", b"x")
        put(self.mod / "1.20.1/oops.txt", b"mrp_" + b"a" * 40)
        plan = {r["label"]: r for r in release.commit_plan(self.art)}
        self.assertEqual((len(plan["1.20.1"]["art"]), plan["1.20.1"]["new"]), (2, ["notes.txt"]))
        self.assertEqual(sorted(plan["1.20.1"]["refused"]), ["fabric/libs/other.jar", "oops.txt"])
        release.commit(self.art, self.job, "New sprite", include_new=True)
        origin = self.t / "origin/1.20.1.git"
        self.assertIn("[skip ci]", sh("git", "--git-dir", str(origin), "log", "-1", "--format=%B", "mc/1.20.1"))
        names = sh("git", "--git-dir", str(origin), "ls-tree", "-r", "--name-only", "mc/1.20.1")
        self.assertIn("notes.txt", names)
        self.assertNotIn("oops", names)
        self.assertNotIn("other.jar", names)
        release.commit(self.art, self.job, "again")
        self.assertIn("1.21.11: nothing to commit", self.job.lines)

    def test_folder_without_an_address(self):
        """A version folder made from a bundle: no remote, though its branch is on the server."""
        self.art.import_art(lambda *_: None)
        d = self.mod / "1.20.1"
        everyone = self.t / "origin/1.21.11.git"
        sh("git", "push", "-q", str(everyone), "HEAD", cwd=d)
        sh("git", "remote", "remove", "origin", cwd=d)
        self.edit("textures/item/a.png", BLUE)
        self.art.export(lambda *_: None)
        sh("git", "add", "-A", cwd=d)
        sh("git", "commit", "-qm", "made before, push failed", cwd=d)
        release.commit(self.art, self.job, "sprite")
        self.assertIn("1.20.1: pushed what was committed before", self.job.lines)
        self.assertEqual(sh("git", "rev-parse", "HEAD", cwd=d),
                         sh("git", "--git-dir", str(everyone), "rev-parse", "mc/1.20.1"))
        release.update(self.art, self.job)
        self.assertIn("1.20.1: up to date", self.job.lines)

    def test_removed_art_stays_removed(self):
        self.art.import_art(lambda *_: None)
        self.tex("1.20.1", "forge", "item/a.png").unlink()
        self.art.export(lambda *_: None)
        self.assertFalse(self.tex("1.20.1", "forge", "item/a.png").exists())
        for v, l in (("1.20.1", "fabric"), ("1.21.11", "neoforge"), ("1.21.11", "fabric")):
            self.tex(v, l, "item/a.png").unlink()
        self.art.export(lambda *_: None)
        self.assertFalse((self.art.master / "textures/item/a.png").exists())
        self.assertEqual((self.art.look(), len(self.art.versions("textures/item/a.png"))), ([], 1))
        self.art.export(lambda *_: None)
        self.assertFalse(self.tex("1.21.11", "fabric", "item/a.png").exists())

    def test_update_refuses_local_code_clash(self):
        self.art.import_art(lambda *_: None)
        self.elsewhere("1.20.1", "forge/build.gradle", b"// theirs")
        put(self.mod / "1.20.1/forge/build.gradle", b"// mine")
        with self.assertRaises(store.Problem):
            release.update(self.art, self.job)
        self.assertEqual((self.mod / "1.20.1/forge/build.gradle").read_bytes(), b"// mine")

    def test_extra_branch(self):
        self.elsewhere("1.20.1", "x.txt", b"x")
        d = self.t / "other/1.20.1"
        sh("git", "checkout", "-qb", "source", cwd=d)
        put(d / "common/assets/demo/textures/item/a.png", RED)
        sh("git", "add", "-A", cwd=d)
        sh("git", "commit", "-qm", "s", cwd=d)
        sh("git", "push", "-qu", "origin", "source", cwd=d)
        self.profile["extra_branches"] = [{"branch": "source"}]
        self.store.save_profile("Demo", self.profile)
        release.update(self.art, self.job)
        self.art.import_art(lambda *_: None)
        self.edit("textures/item/a.png", BLUE)
        self.art.export(lambda *_: None)
        release.commit(self.art, self.job, "sprite")
        self.assertEqual(subprocess.run(["git", "--git-dir", str(self.t / "origin/1.20.1.git"), "show",
                         "source:common/assets/demo/textures/item/a.png"], capture_output=True).stdout, BLUE)

    # ---- build ----
    @unittest.skipIf(sys.platform == "win32", "uses a shell script as gradlew")
    def test_build(self):
        put(self.mod / "jars/demo-fabric-1.20.1-1.1.0.jar", b"old name")
        game = self.t / "game/minecraft/mods"
        put(game / "demo-0.9.jar", b"old")
        self.profile["install"] = [{"version": "1.20.1", "loader": "forge", "mods_folder": str(game), "replaces": ["demo-*.jar"]}]
        self.store.save_profile("Demo", self.profile)
        release.build(self.store, self.art, self.job)
        self.assertEqual(sorted(f.name for f in (self.mod / "jars").glob("*.jar")), [
            "demo-fabric-mc1.20.1-1.2.0.jar", "demo-fabric-mc1.21.11-1.2.0.jar",
            "demo-forge-mc1.20.1-1.2.0.jar", "demo-neoforge-mc1.21.11-1.2.0.jar"])
        self.assertTrue((self.mod / "jars/old/demo-fabric-1.20.1-1.1.0.jar").is_file())
        self.assertEqual([f.name for f in game.iterdir()], ["demo-forge-mc1.20.1-1.2.0.jar"])
        self.assertTrue(any("j17" in l for l in self.job.lines) and any("j21" in l for l in self.job.lines))
        kept = lambda: {r["version"] + "/" + r["loader"] for r in self.job.results if r.get("kept")}
        self.assertEqual(kept(), set())
        everything = {"1.20.1/forge", "1.20.1/fabric", "1.21.11/neoforge", "1.21.11/fabric"}
        release.build(self.store, self.art, self.job)
        self.assertEqual(kept(), everything)
        put(self.mod / "1.20.1/README.md", b"for people")
        put(self.mod / "1.20.1/forge/src/New.java", b"new")
        release.build(self.store, self.art, self.job)
        self.assertEqual(kept(), everything - {"1.20.1/forge"})
        sh("git", "add", "-A", cwd=self.mod / "1.20.1")
        sh("git", "commit", "-qm", "new", cwd=self.mod / "1.20.1")
        put(self.mod / "1.20.1/common/src/Both.java", b"shared by both loaders")
        (self.mod / "jars/demo-fabric-mc1.21.11-1.2.0.jar").unlink()
        release.build(self.store, self.art, self.job, ["1.21.11"])
        self.assertEqual(kept(), {"1.21.11/neoforge"})
        release.build(self.store, self.art, self.job)
        self.assertEqual(kept(), {"1.21.11/neoforge", "1.21.11/fabric"})
        sh("git", "add", "-A", cwd=self.mod / "1.20.1")
        sh("git", "commit", "-qm", "both", cwd=self.mod / "1.20.1")
        release.build(self.store, self.art, self.job)
        self.assertEqual(kept(), everything)                         # committing what was built changes nothing
        version.put(self.art, "1.2.1", ["1.20.1"])
        release.build(self.store, self.art, self.job)
        self.assertEqual(kept(), {"1.21.11/neoforge", "1.21.11/fabric"})
        release.build(self.store, self.art, self.job, rebuild=True)
        self.assertEqual(kept(), set())
        put(self.mod / "1.21.11/fabric/break", b"")
        with self.assertRaises(store.Problem):
            release.build(self.store, self.art, self.job)
        self.assertIn("cannot find symbol", self.job.report)

    @unittest.skipIf(sys.platform == "win32", "uses a shell script as gradlew")
    def test_builds_at_the_same_time(self):
        store.write_json(self.store.dir / "settings.json", dict(self.store.settings(), builds_at_once=3))
        busy = self.t / "busy"
        busy.mkdir()
        slow = GRADLEW.replace("mkdir -p", "touch %s/$$; ls %s | wc -l >> %s; sleep 0.6; rm %s/$$\nmkdir -p" % (busy, busy, self.t / "seen", busy), 1)
        folders = [self.mod / v / l for v, l in (("1.20.1", "forge"), ("1.20.1", "fabric"), ("1.21.11", "neoforge"), ("1.21.11", "fabric"))]
        for d in folders:
            put(d / "gradlew", slow % "demo-1.2.0.jar")
        clash = "if [ ! -f build/once ]; then mkdir -p build; touch build/once; echo 'Timeout waiting to lock x'; exit 1; fi\n"
        put(folders[3] / "gradlew", (slow % "demo-1.2.0.jar").replace("#!/bin/sh\n", "#!/bin/sh\n" + clash))
        job = server.Job(self.store, "build")
        res = release.build(self.store, self.art, job)
        self.assertEqual([r["ok"] for r in res], [True] * 4)
        self.assertEqual(max(int(n) for n in (self.t / "seen").read_text().split()), 3)
        self.assertIn("  trying this one again when the others are done", job.lines)
        starts = [i for i, l in enumerate(job.lines) if l.startswith("== ")]     # the logs aren't mixed
        for a, b in zip(starts, starts[1:] + [len(job.lines)]):
            self.assertLessEqual(sum("java /" in l for l in job.lines[a:b]), 1)
        put(folders[0] / "break", b"")
        with self.assertRaises(store.Problem):
            release.build(self.store, self.art, job)
        self.assertIn("cannot find symbol", job.report)
        self.assertIn("nothing changed", "\n".join(job.lines))
        for d in folders:
            put(d / "gradlew", "#!/bin/sh\necho $$ >> %s\nsleep 30\n" % (self.t / "pids"))
        (folders[0] / "break").unlink()
        stop = threading.Timer(1.5, job.cancel)
        stop.start()
        started = time.time()
        with self.assertRaises(server.Stopped):
            release.build(self.store, self.art, job)
        self.assertLess(time.time() - started, 8)
        self.assertEqual((len((self.t / "pids").read_text().split()), job.procs), (3, set()))
        job.file.close()

    # ---- upload ----
    def test_earlier_uploads(self):
        p = dict(self.profile, upload={"modrinth": "demo-mod", "curseforge": "12"})
        put(self.mod / "jars/.uploaded-curseforge.txt", "demo-forge-mc1.20.1-1.9.0.jar\ndemo-fabric-mc1.20.1-1.10.0.jar\n")
        found = [{"version_number": "1.10.0", "changelog": n, "date_published": "2026-01-0%dT10:00:00.123Z" % i, "downloads": 5, "loaders": [l],
                  "game_versions": [v], "version_type": "beta", "files": [{"filename": "demo-%s-mc%s-1.10.0.jar" % (l, v)}]}
                 for i, n, l, v in ((3, "- New", "fabric", "1.20.1"), (4, "- New", "forge", "1.20.1"), (5, "- New, and a fix", "fabric", "1.9.4"))]
        with mock.patch.object(publish, "modrinth", lambda path: found):
            r = uploads.view(self.art.dir, p)
        new, old = r["updates"]
        self.assertEqual((new["version"], new["downloads"], new["channels"], old["version"], old["notes"], old["when"]), ("1.10.0", 15, ["beta"], "1.9.0", [], None))
        self.assertEqual([(n["text"], len(n["files"])) for n in new["notes"]], [("- New, and a fix", 1), ("- New", 2)])
        self.assertEqual([(f["minecraft"], f["loader"], sorted(f["sites"])) for f in new["files"]],
                         [("1.9.4", "fabric", ["modrinth"]), ("1.20.1", "fabric", ["curseforge", "modrinth"]), ("1.20.1", "forge", ["modrinth"])])
        uploads.record(self.art.dir, "curseforge", {"file": "demo-forge-mc1.20.1-1.11.0.jar", "version": "1.11.0", "loader": "forge"}, "- Third", "release")

        def refuse(path):
            raise publish.Refused(404, "no")
        with mock.patch.object(publish, "modrinth", refuse):
            r = uploads.view(self.art.dir, p)
        self.assertIn("with a key", r["problem"])
        self.assertEqual([(u["version"], [n["text"] for n in u["notes"]][-1:]) for u in r["updates"]], [("1.11.0", ["- Third"]), ("1.10.0", ["- New"]), ("1.9.0", [])])

    def test_ranges(self):
        for v, spec, ok in (("1.19.2", ">=1.19 <1.19.3", True), ("1.19.3", ">=1.19 <1.19.3", False), ("1.21.4", "~1.21.4", True),
                            ("1.22", "~1.21.4", False), ("1.20.6", "1.20.x", True), ("1.2", "1.20.x", False)):
            self.assertEqual(publish.in_fabric(v, spec), ok, (v, spec))
        for v, spec, ok in (("1.19.2", "[1.19,1.19.3)", True), ("1.19.3", "[1.19,1.19.3)", False), ("1.20.4", "[1.20.4]", True),
                            ("1.21.1", "[1.21,)", True), ("1.20", "1.20.1", False)):
            self.assertEqual(publish.in_maven(v, spec), ok, (v, spec))
        self.assertTrue(publish.in_name("26.1.2", "26.1"))
        self.assertFalse(publish.in_name("1.20.2", "1.20-1.20.1"))

    @unittest.skipIf(sys.platform == "win32", "uses a shell script as gradlew")
    def test_upload(self):
        sent = []

        class Site(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                if self.path.startswith("/project/draft") and self.headers.get("Authorization") != "m" * 30:
                    return self.answer({"error": "not_found"}, 404)
                out = {"/tag/game_version": [{"version": v, "version_type": "release"} for v in ("1.20.1", "1.21.11", "26.4-rc-2")],
                       "/project/draft": {"id": "PROJ"}, "/project/PROJ": {"id": "PROJ"}, "/project/PROJ/version": [{"files": [{"filename": "demo-forge-mc1.20.1-1.2.0.jar"}]}],
                       "/project/helper": {"id": "HELP"}, "/project/fabric-api": {"id": "FAPI"},
                       "/game/version-types": [{"id": 1, "slug": "minecraft-1-20"}, {"id": 2, "slug": "modloader"}, {"id": 3, "slug": "environment"}],
                       "/game/versions": [{"id": 11, "name": "1.20.1", "gameVersionTypeID": 1}, {"id": 12, "name": "1.21.11", "gameVersionTypeID": 1},
                                          {"id": 21, "name": "Fabric", "gameVersionTypeID": 2}, {"id": 22, "name": "Forge", "gameVersionTypeID": 2},
                                          {"id": 23, "name": "NeoForge", "gameVersionTypeID": 2}, {"id": 31, "name": "Client", "gameVersionTypeID": 3}]}[self.path]
                self.answer(out)

            def do_POST(self):
                body = self.rfile.read(int(self.headers["Content-Length"]))
                sent.append((self.path, self.headers.get("Authorization") or self.headers.get("X-Api-Token"),
                             json.loads(re.search(rb"\r\n\r\n(\{.*?\})\r\n--", body, re.S).group(1)), re.search(rb'filename="([^"]+)"', body).group(1).decode()))
                self.answer({"id": 1})

            def answer(self, v, code=200):
                b = json.dumps(v).encode()
                self.send_response(code)
                self.send_header("Content-Length", str(len(b)))
                self.end_headers()
                self.wfile.write(b)
        web = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Site)
        threading.Thread(target=web.serve_forever, daemon=True).start()
        publish.MODRINTH = publish.CURSEFORGE = "http://127.0.0.1:%d" % web.server_port
        try:
            self.profile["upload"] = {"modrinth": "PROJ", "curseforge": "77", "pages": {"helper": "helper"}}
            self.store.save_profile("Demo", self.profile)
            release.build(self.store, self.art, self.job)
            put(self.mod / "jars/changelog.md", b"- Better")
            plan = publish.plan(self.profile)
            self.assertEqual(len(plan["jobs"]), 4)
            with self.assertRaises(store.Problem):
                publish.upload(self.profile, plan, self.job, ["modrinth"])
            self.assertEqual(sent, [])
            publish.set_key("modrinth", "m" * 30)
            publish.set_key("curseforge", "c" * 30)
            publish.time = type("T", (), {"sleep": staticmethod(lambda s: None)})
            publish.upload(self.profile, plan, self.job, ["modrinth", "curseforge"])
            self.assertEqual(len(sent), 7)
            self.assertNotIn("m" * 30, "\n".join(self.job.lines))
            fabric = next(s for s in sent if s[0] == "/version" and "fabric-mc1.20.1" in s[3])
            self.assertEqual({d["project_id"] for d in fabric[2]["dependencies"]}, {"FAPI", "HELP"})
            cf = next(s for s in sent if "upload-file" in s[0] and "forge-mc1.20.1" in s[3])
            self.assertEqual((cf[1], cf[2]["gameVersions"]), ("c" * 30, [11, 22, 31]))
            self.assertFalse(any(j["curseforge"] for j in publish.plan(self.profile)["jobs"]))
            self.assertEqual(fabric[2]["project_id"], "PROJ")
            # A project that isn't public is only there for its owner's key.
            up = self.profile["upload"]
            up["modrinth"] = "https://modrinth.com/mod/draft?x=1"
            self.assertEqual(publish.plan(self.profile)["projects"]["modrinth"], "PROJ")
            publish.set_key("modrinth", "")
            hidden = publish.plan(self.profile)
            self.assertTrue(any("set the Modrinth key" in n for n in hidden["notes"]))
            self.assertFalse(any(j["modrinth"] for j in hidden["jobs"]))
            up["curseforge"] = ""
            with self.assertRaises(store.Problem):
                publish.plan(self.profile)
            up["curseforge"] = "my-mod"
            with self.assertRaises(store.Problem):
                publish.plan(self.profile)
        finally:
            web.shutdown()
            web.server_close()
            publish.KEYS.clear()

    # ---- licenses ----
    def test_licenses_on_modrinth(self):
        self.assertEqual(licenses.spdx(" MIT "), "MIT")
        self.assertEqual(licenses.spdx("MIT Code, All Rights Reserved Assets"), "LicenseRef-MIT-Code-All-Rights-Reserved-Assets")
        for bad in ("", "  ", "???"):
            with self.assertRaises(store.Problem):
                licenses.spdx(bad)
        sent, key = [], "m" * 30

        class Site(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                ok = self.path in ("/project/PROJ", "/LICENSE")
                self.send_response(200 if ok else 404)
                self.end_headers()
                self.wfile.write(b'{"license": {"id": "MIT", "name": "MIT License", "url": null}}' if ok else b"{}")

            def do_PATCH(self):
                sent.append((self.path, json.loads(self.rfile.read(int(self.headers["Content-Length"])).decode())))
                self.send_response(204 if self.headers.get("Authorization") == key else 401)
                self.end_headers()
        web = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Site)
        threading.Thread(target=web.serve_forever, daemon=True).start()
        publish.MODRINTH = base = "http://127.0.0.1:%d" % web.server_port
        try:
            self.assertEqual(licenses.view(self.store)["mods"][0]["now"], None)
            self.profile.update(upload={"modrinth": "PROJ"}, license_link=base + "/nothing")
            self.store.save_profile("Demo", self.profile)
            self.store.save_profile("Other", {"name": "Other", "path": str(self.mod)})
            self.assertEqual(licenses.view(self.store)["mods"][0]["now"]["id"], "MIT")
            publish.set_key("modrinth", key)
            with self.assertRaises(store.Problem):       # a link that nobody can open is not sent
                licenses.change(self.store, self.job, "My Terms", ["Demo"])
            self.assertEqual(sent, [])
            self.profile["license_link"] = base + "/LICENSE"
            self.store.save_profile("Demo", self.profile)
            with self.assertRaises(store.Problem):       # one without a project doesn't hold up the others
                licenses.change(self.store, self.job, "My Terms", ["Other", "Demo"])
            self.assertEqual(sent, [("/project/PROJ", {"license_id": "LicenseRef-My-Terms", "license_url": base + "/LICENSE"})])
            licenses.change(self.store, self.job, "MIT", ["Demo"])
            self.assertEqual(sent[-1][1], {"license_id": "MIT", "license_url": None})
            self.assertEqual(self.store.settings()["license"], "MIT")
            publish.set_key("modrinth", "x" * 30)
            with self.assertRaises(store.Problem):
                licenses.change(self.store, self.job, "MIT", ["Demo"])
        finally:
            web.shutdown()
            web.server_close()
            publish.KEYS.clear()

    # ---- recordings ----
    def test_recordings_come_from_the_newest_version_that_has_them(self):
        old, new = (Path(d) for _, d in (layout.repos(self.profile["path"])[0], layout.repos(self.profile["path"])[-1]))
        own = self.store.mods_dir / "Demo" / "recordings"
        self.assertEqual(recordings.listing(self.profile, own), [])
        put(old / "tools/recordings/helper.moves.json.gz", b"old")
        put(old / "tools/recordings/other.moves.json.gz", b"other")
        put(old / "tools/recordings/bad name.moves.json.gz", b"x")
        put(new / "tools/recordings/helper.moves.json.gz", b"new")
        found = {r["name"]: r["version"] for r in recordings.listing(self.profile, own)}
        self.assertEqual(found, {"helper": new.name, "other": old.name})
        self.assertEqual(recordings.packed(self.profile, own, new.name, "helper"), b"new")
        put(own / "helper.moves.json.gz", b"own")
        self.assertEqual(recordings.packed(self.profile, own, new.name, "helper"), b"own")
        self.assertEqual(len(recordings.listing(self.profile, own)), 2)
        for v, n in ((new.name, "other"), (new.name, "../helper"), ("9.9", "helper")):
            with self.assertRaises(store.Problem):
                recordings.packed(self.profile, own, v, n)

    # ---- server ----
    def test_other_websites_are_refused(self):
        server.Handler.app = server.App(self.store)
        web = http.server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=web.serve_forever, daemon=True).start()

        def ask(method, path, headers):
            c = http.client.HTTPConnection("127.0.0.1", web.server_port)
            c.request(method, path, b"{}" if method == "POST" else None, headers)
            return c.getresponse().status
        self.assertEqual(ask("GET", "/api/mods", {}), 200)
        self.assertEqual(ask("GET", "/api/mods", {"Host": "evil.example"}), 403)
        self.assertEqual(ask("POST", "/api/cancel", {}), 403)
        self.assertEqual(ask("POST", "/api/cancel", {"X-Mod-Manager": "1"}), 200)
        self.assertEqual(ask("GET", "/../manager/store.py", {}), 404)
        web.shutdown()
        web.server_close()


if __name__ == "__main__":
    unittest.main()
