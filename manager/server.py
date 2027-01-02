"""The local page: a small web server that only this PC can reach."""
import json
import os
import re
import subprocess
import socket
import sys
import threading
import time
import traceback
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import github, layout, licenses, models, publish, recordings, release, uploads, version
from .art import Art, read
from .store import REPO, Problem, Store, quiet_flags, write_bytes, write_json

PORT = int(os.environ.get("MOD_MANAGER_PORT", "8790"))
WEB = REPO / "web"
STARTED = time.time()


class Stopped(Problem):
    pass


class Job:
    """One piece of work at a time, with a log the page can follow."""

    def __init__(self, store, title):
        self.title, self.lines, self.state = title, [], "running"
        self.report, self.results, self.error, self.next = None, [], None, None
        self.step, self.stop, self.procs = "", False, set()
        self.lock = threading.Lock()
        name = re.sub(r"[^\w.-]+", "-", title)
        self.file = open(str(store.dir / "logs" / (time.strftime("%Y-%m-%d_%H%M%S_") + name + ".log")), "w",
                         encoding="utf-8", buffering=1 << 16)
        for old in sorted((store.dir / "logs").glob("*.log"))[:-40]:
            try:
                old.unlink()
            except OSError:
                pass

    def log(self, line=""):
        with self.lock:
            for l in str(line).split("\n"):
                self.lines.append(l)
                self.file.write(l + "\n")

    def mark(self):
        return len(self.lines)

    def since(self, n):
        return self.lines[n:]

    def check(self):
        if self.stop:
            raise Stopped("Stopped")

    def run(self, cmd, cwd, env=None, check=True, log=None):
        """Runs a program and logs what it says. Several may run at once."""
        self.check()
        extra = quiet_flags() if sys.platform == "win32" else {"start_new_session": True}
        proc = subprocess.Popen(cmd, cwd=str(cwd), env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, **extra)
        with self.lock:
            self.procs.add(proc)
        if self.stop:       # Stop was pressed while it started
            self.kill(proc)
        for raw in proc.stdout:
            (log or self.log)("    " + raw.decode("utf-8", "replace").rstrip())
        code = proc.wait()
        with self.lock:
            self.procs.discard(proc)
        self.check()
        if check and code:
            raise Problem("%s failed (%d)" % (Path(cmd[0]).name, code))
        return code

    def cancel(self):
        self.stop = True
        with self.lock:
            procs = list(self.procs)
        for p in procs:
            self.kill(p)

    @staticmethod
    def kill(p):
        if sys.platform == "win32":
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)], capture_output=True, **quiet_flags())
        else:
            import signal
            try:
                os.killpg(p.pid, signal.SIGKILL)
            except OSError:
                pass

    def view(self, since):
        return {"title": self.title, "state": self.state, "step": self.step, "error": self.error, "next": self.next,
                "report": self.report, "results": self.results, "count": len(self.lines),
                "lines": self.lines[max(since, len(self.lines) - 3000):]}


class App:
    def __init__(self, store):
        self.store, self.arts, self.job, self.plans = store, {}, None, {}
        self.hubs = {}
        self.lock = threading.Lock()

    def art(self, key):
        self.store.profile(key)
        with self.lock:
            if key not in self.arts:
                self.arts[key] = Art(self.store, key)
            return self.arts[key]

    def hub(self, key):
        a = self.art(key)
        with self.lock:
            if key not in self.hubs:
                self.hubs[key] = github.Github(a)
                if self.hubs[key].now["when"] and "made" not in self.hubs[key].now:
                    self.hubs[key].refresh()
            return self.hubs[key]

    def start(self, title, work):
        with self.lock:
            if self.job and self.job.state == "running":
                raise Problem("Still busy with: %s" % self.job.title)
            job = self.job = Job(self.store, title)

        def run():
            try:
                work(job)
                job.state = "done"
            except Problem as e:
                job.error, job.state = str(e), "stopped" if job.stop else "failed"
                job.log("\n" + str(e))
            except Exception:
                job.error, job.state = "The manager itself hit a problem", "failed"
                job.log(traceback.format_exc())
                job.report = job.report or "Mod manager error during: %s\n```\n%s```" % (title, traceback.format_exc())
            job.file.close()
        threading.Thread(target=run, daemon=True).start()
        return {"ok": True}

    def watch(self):
        """Puts every save in the history, also while the page is closed. Only looks at sizes and times."""
        while True:
            time.sleep(3)
            for k in self.store.keys():
                try:
                    a = self.art(k)
                    if a.state["imported"]:
                        a.look()
                except Exception:
                    pass

    # ---- what the page asks for -------------------------------------------------------------------------------
    def get_mods(self, q):
        out = []
        for k in self.store.keys():
            p, a = self.store.profile(k), self.art(k)
            out.append({"key": k, "name": p["name"], "imported": a.state["imported"], "found": Path(p["path"]).is_dir(),
                        "assets": len(a.state["assets"]),
                        "changes": len(a.look()) + a.lang.stamp()["changes"] if a.state["imported"] else 0})
        return {"mods": out, "data": str(self.store.dir), "keys": {s: bool(publish.key(s)) for s in ("modrinth", "curseforge")},
                "stale": any(f.stat().st_mtime > STARTED for f in (REPO / "manager").glob("*.py"))}

    def get_mod(self, q):
        k = q["mod"]
        p, a = self.store.profile(k), self.art(k)
        builds = [{"version": v, "loaders": [l for l, _ in layout.loader_projects(d)]} for v, d in layout.repos(p["path"])]
        return {"key": k, "profile": p, "imported": a.state["imported"], "builds": builds,
                "changelog": publish.changelog(p) if Path(p["path"]).is_dir() else "",
                "recordings": recordings.listing(p, self.store.mods_dir / k / "recordings"),
                "at_once": release.at_once(self.store.settings()),
                "has_tests": bool(p.get("test_tasks") or p.get("test_tasks_in_build"))}

    def get_assets(self, q):
        a = self.art(q["mod"])
        listing = a.listing()
        return {"assets": listing, "lang": a.lang.stamp(), "github": self.hub(q["mod"]).view(listing)}

    def get_lang(self, q):
        """The texts. Looks for changes in the mod's own files first, unless a step is just working on them."""
        a = self.art(q["mod"])
        if not (self.job and self.job.state == "running"):
            a.lang.sync()
        return a.lang.view()

    def get_changes(self, q):
        a = self.art(q["mod"])
        hub = self.hub(q["mod"])
        out = {"changes": [dict(c, modified=hub.modified(c["id"], c["hash"], a.master / c["id"])[0]) for c in a.look()]}
        if q.get("outside"):
            out["outside"], targets, found = [], a.targets(), a.outside()
            pulled = {(i, h) for i, f in a.state["incoming"].items() for h in f}
            if any(h[:12] not in hub.now.get("made", {}).get(i, {}) for i, h in pulled):
                hub.refresh()       # another program pulled: look up when these were made
            for i, f in found.items():
                for h, ts in f.items():
                    where = "github" if (i, h) in pulled else "textures" if ts == ["folder"] else "versions"
                    file = None if where == "github" else a.place(targets, ts[0], a.state["assets"][i]["places"][ts[0]])
                    date, title = hub.modified(i, h, file)
                    out["outside"].append({"id": i, "hash": h, "targets": ts, "from": where, "date": date, "title": title,
                                           "mine_date": hub.modified(i, a.file_hash(a.master / i), a.master / i)[0]})
        return out

    def get_history(self, q):
        a = self.art(q["mod"])
        s = a.state["assets"].get(q["id"], {"places": {}})
        return {"versions": a.versions(q["id"]), "places": s["places"]}

    def get_models(self, q):
        return models.views(self.art(q["mod"]), self.store.settings(), q["id"])

    def get_uploads(self, q):
        """What was uploaded before. With quick: only what is already known here."""
        return uploads.view(self.store.mod_dir(q["mod"]), self.store.profile(q["mod"]), not q.get("quick"))

    def get_licenses(self, q):
        return licenses.view(self.store)

    def get_version(self, q):
        return version.view(self.art(q["mod"]))

    def get_commit(self, q):
        return {"rows": release.commit_plan(self.art(q["mod"]))}

    def get_job(self, q):
        return self.job.view(int(q.get("since", 0))) if self.job else {"state": "none"}

    def post_add(self, b):
        path = Path(b["path"].strip().strip('"'))
        if not path.is_dir():
            raise Problem("There is no folder %s" % path)
        for k in self.store.keys():
            if Path(self.store.profile(k)["path"]) == path:
                raise Problem("That folder is already here, as %s" % k)
        profile, rs = layout.detect(path)
        if not rs:
            raise Problem("No Gradle project found there (looked for version folders like 1.21.1, or a build.gradle)")
        base = re.sub(r"[^A-Za-z0-9_.-]+", "-", path.name).strip("-.") or "mod"
        k, n = base, 2
        while (self.store.mods_dir / k / "mod.json").exists():
            k, n = "%s-%d" % (base, n), n + 1
        self.store.save_profile(k, profile)
        return {"key": k}

    def post_browse(self, b):
        code = ("import tkinter,tkinter.filedialog as f;r=tkinter.Tk();r.withdraw();"
                "r.attributes('-topmost',True);import sys;sys.stdout.buffer.write(f.askdirectory().encode('utf-8'))")
        r = subprocess.run([sys.executable, "-c", code], capture_output=True, **quiet_flags())
        if r.returncode:
            raise Problem("No folder picker here. Paste the path instead.")
        return {"path": r.stdout.decode("utf-8")}

    def post_profile(self, b):
        self.store.save_profile(b["mod"], b["profile"])
        return {"ok": True}

    def post_import(self, b):
        a = self.art(b["mod"])
        return self.start("Import art: " + self.store.profile(b["mod"])["name"], lambda job: (a.import_art(job.log), a.lang.sync(job.log)))

    def post_open(self, b):
        """Opens the folder of an asset or a lang file, with the file selected. Nothing else can be opened."""
        a = self.art(b["mod"])
        a.check(b["id"])
        f = (a.lang.master if b.get("lang") else a.master) / b["id"]
        if not f.is_file():
            raise Problem("That file is gone. Restore it from its history.")
        if sys.platform == "win32":
            subprocess.Popen('explorer /select,"%s"' % f)
        elif sys.platform == "darwin":
            subprocess.Popen(["open", "-R", str(f)])
        else:
            subprocess.Popen(["xdg-open", str(f.parent)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return {"ok": True}

    def post_restore(self, b):
        self.art(b["mod"]).restore(b["id"], b["hash"])
        return {"ok": True}

    def post_settle(self, b):
        self.art(b["mod"]).settle(b["id"], b["hash"], bool(b["take"]))
        return {"ok": True}

    def post_lang(self, b):
        """One change to the texts: {"do": what, ...}. Answers with how they are now."""
        lang, do = self.art(b["mod"]).lang, b["do"]
        if do == "set":
            lang.set(b["file"], b["key"], b["text"], b.get("scope"), b.get("after"))
        elif do == "remove":
            lang.remove(b["id"], b["key"])
        elif do == "everywhere":
            lang.everywhere(b["file"], b["key"], bool(b.get("fill")))
        elif do == "back":
            lang.back(b["file"], b["key"])
        elif do == "add":
            lang.add(b["id"], b["code"])
        elif do == "settle":
            lang.settle(b["file"], b["key"], b["text"], bool(b["take"]))
        elif do == "restore":
            lang.restore(b["file"], b["hash"])
        else:
            raise Problem("?")
        return lang.view()

    def post_github(self, b):
        """Pull, push, or a choice between GitHub's sprite and the one here."""
        k, do = b["mod"], b["do"]
        hub, name = self.hub(k), self.store.profile(k)["name"]
        if do == "pull":
            return self.start("%s: pull from GitHub" % name, hub.pull)
        if do == "push":
            return self.start("%s: push sprites" % name, lambda job: hub.push(job, (b.get("message") or "").strip()))
        if do == "settle":
            hub.settle(b["id"], b["hash"], bool(b["take"]))
        elif do == "settle_all":
            hub.settle_all(b["kind"], bool(b["take"]))
        else:
            raise Problem("?")
        return {"ok": True}

    def post_at_once(self, b):
        """How many builds run at the same time, for every mod."""
        write_json(self.store.dir / "settings.json", dict(self.store.settings(), builds_at_once=max(1, min(8, int(b["n"])))))
        return {"at_once": release.at_once(self.store.settings())}

    def post_split(self, b):
        self.art(b["mod"]).split(b["id"], b["name"])
        return {"ok": True}

    def post_changelog(self, b):
        write_bytes(release.jars_dir(self.store.profile(b["mod"])) / "changelog.md", (b["text"].strip() + "\n").encode("utf-8"))
        return {"ok": True}

    def post_key(self, b):
        publish.set_key(b["site"], b["value"])
        return {"ok": True}

    def post_run(self, b):
        """Runs the ticked steps in order. The upload step only makes the plan; post_upload carries it out."""
        k, steps = b["mod"], b["steps"]
        p, a = self.store.profile(k), self.art(k)
        number = (b.get("number") or "").strip()
        if "version" in steps and not number:
            raise Problem("Pick the new version number first")
        message = (b.get("message") or "").strip() or ("Version " + number if "version" in steps else "")
        if "commit" in steps and not message:
            raise Problem("Write a line about what changed first")
        versions, loaders = b.get("versions") or None, b.get("loaders") or None

        def work(job):
            for s in ("update", "version", "export", "build", "commit", "upload"):
                if s not in steps and not (s == "export" and "build" in steps and a.state["imported"]):
                    continue
                job.check()
                job.step = s
                job.log("\n#### %s" % s.capitalize())
                if s == "update":
                    self.hub(k).pull(job, versions, bool(b.get("get_new")))
                elif s == "version":
                    version.put(a, number, versions, job.log)
                elif s == "export":
                    a.export(job.log)
                    a.lang.export(job.log)
                elif s == "build":
                    release.build(self.store, a, job, versions, loaders, bool(b.get("tests")), b.get("install", True),
                                  rebuild=bool(b.get("rebuild")))
                elif s == "commit":
                    release.commit(a, job, message, versions, bool(b.get("include_new")), bool(b.get("ci")))
                    self.hub(k).refresh()
                else:
                    plan = publish.plan(p)
                    self.plans = {plan["id"]: (k, plan)}
                    job.next = {"mod": k, "plan": plan}
                    job.log("The upload plan is ready to look at. Nothing is uploaded yet.")
        return self.start("%s: %s" % (p["name"], ", ".join(steps)), work)

    def post_upload(self, b):
        k, plan = self.plans.get(b["plan"], (None, None))
        if not plan or k != b["mod"]:
            raise Problem("Make a new upload plan first")
        p = self.store.profile(k)
        sites = [s for s in ("modrinth", "curseforge") if s in b["sites"] and p.get("upload", {}).get(s)]
        if not sites:
            raise Problem("Tick at least one site")
        return self.start("%s: upload" % p["name"], lambda job: publish.upload(p, plan, job, sites, b.get("channel", "release"),
                                                                                lambda *x: uploads.record(self.store.mod_dir(k), *x)))

    def post_license(self, b):
        """Changes the license that the ticked mods show on Modrinth."""
        licenses.spdx(b["name"])
        if not b["mods"]:
            raise Problem("Tick at least one mod")
        if not publish.key("modrinth"):
            raise Problem("Set the Modrinth key first")
        return self.start("Licenses on Modrinth", lambda job: licenses.change(self.store, job, b["name"], b["mods"]))

    def post_cancel(self, b):
        if self.job and self.job.state == "running":
            self.job.cancel()
        return {"ok": True}


class Handler(BaseHTTPRequestHandler):
    app = None
    protocol_version = "HTTP/1.1"       # the browser keeps its connections instead of making one for every picture
    timeout = 120
    wbufsize = -1
    disable_nagle_algorithm = True
    types = {".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml"}

    def log_message(self, *a):
        pass

    def reply(self, code, body, kind="application/json", keep=False, packed=False):
        if not isinstance(body, bytes):
            body = json.dumps(body).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", kind + ("; charset=utf-8" if kind.startswith(("text", "application/json")) else ""))
        if packed:
            self.send_header("Content-Encoding", "gzip")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "max-age=31536000, immutable" if keep else "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; img-src 'self' data:; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(body)

    def local(self):
        """Refuses other websites: only the page itself, opened at a local address, may talk to the server."""
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0]
        return host in ("localhost", "127.0.0.1")

    def answer(self, fn, arg):
        try:
            self.reply(200, fn(arg))
        except Problem as e:
            self.reply(400, {"error": str(e)})
        except (KeyError, ValueError, TypeError, AttributeError) as e:
            traceback.print_exc()
            self.reply(400, {"error": "Something is wrong in the request or this mod's settings: %r" % e})
        except (BrokenPipeError, ConnectionError):
            pass
        except Exception as e:
            traceback.print_exc()
            self.reply(500, {"error": "The manager hit a problem: %r" % e})

    def do_GET(self):
        if not self.local():
            return self.reply(403, {"error": "local only"})
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        if u.path == "/api/picture":
            try:
                a = self.app.art(q["mod"])
                a.check(q["id"])
                data = a.old(q["id"], q["hash"]) if q.get("hash") else read(a.master / q["id"])
                return self.reply(200 if data else 404, data or b"", "image/png", keep=bool(q.get("hash")))
            except (Problem, KeyError):
                try:    # not in the history yet: the file as it is now
                    data = read(self.app.art(q["mod"]).master / q["id"])
                except (Problem, KeyError):
                    data = None
                return self.reply(200 if data else 404, data or b"", "image/png")
        if u.path == "/api/texture":
            try:
                data = models.texture(self.app.art(q["mod"]), self.app.store.settings(), q["version"], q["ref"])
            except (Problem, KeyError):
                data = None
            return self.reply(200 if data else 404, data or b"", "image/png")
        if u.path == "/api/recording":
            try:
                data = recordings.packed(self.app.store.profile(q["mod"]), self.app.store.mods_dir / q["mod"] / "recordings",
                                         q["version"], q["name"])
            except (Problem, KeyError) as e:
                return self.reply(404, {"error": str(e)})
            return self.reply(200, data, packed=True, keep=bool(q.get("stamp")))
        if u.path.startswith("/api/"):
            fn = getattr(self.app, "get_" + u.path[5:], None)
            return self.answer(fn, q) if fn else self.reply(404, {"error": "?"})
        f = WEB / (u.path.strip("/") or "index.html")
        if f.parent != WEB or not f.is_file():
            return self.reply(404, b"", "text/plain")
        self.reply(200, f.read_bytes(), self.types.get(f.suffix, "application/octet-stream"))

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(min(n, 4 << 20))
        if not self.local() or self.headers.get("X-Mod-Manager") != "1":
            return self.reply(403, {"error": "local only"})
        fn = getattr(self.app, "post_" + urlparse(self.path).path[5:], None)
        if not fn:
            return self.reply(404, {"error": "?"})
        self.answer(lambda _: fn(json.loads(body or b"{}")), None)


def main():
    try:
        app = App(Store())
    except Problem as e:
        sys.exit(str(e))
    Handler.app = app
    url = "http://127.0.0.1:%d/" % PORT
    try:
        server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    except OSError:
        print("It is already running: %s" % url)
        webbrowser.open(url)
        return
    server.daemon_threads = True
    try:    # "localhost" means ::1 first on Windows; nobody listening there costs a wait on every connection
        class Six(ThreadingHTTPServer):
            address_family, daemon_threads = socket.AF_INET6, True
        threading.Thread(target=Six(("::1", PORT), Handler).serve_forever, daemon=True).start()
    except OSError:
        pass
    threading.Thread(target=app.watch, daemon=True).start()
    print("Mod manager: %s\nData folder: %s\nClose this window to stop it." % (url, app.store.dir))
    if "--no-browser" not in sys.argv:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
