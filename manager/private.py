"""python -m manager.private: checks that nothing personal is in this repository before it is pushed.

Looks for keys, home folders and e-mail addresses, and for the names, ids and paths of the mods set up on this PC
(read from the data folder, never written down here). Checks the files and every commit not yet pushed.
"""
import getpass
import re
import subprocess
import sys

from .store import REPO, Problem, Store

PATTERNS = {
    "a key": r"mrp_[A-Za-z0-9]{20,}|gh[pousr]_[A-Za-z0-9]{30,}|github_pat_\w{30,}|PRIVATE KEY-----",
    "a home folder": r"(?i)[a-z]:[\\/]+users[\\/]+\w+|/Users/\w+|/home/\w+",
    "an e-mail address": r"\b[\w.+-]+@(?!example\.com)[\w-]+\.[a-z]{2,}\b",
}


def personal_words():
    words = {getpass.getuser()}
    try:
        store = Store()
        for k in store.keys():
            p = store.profile(k)
            words |= {k, p.get("name", ""), p.get("mod_id", ""), p.get("jar_name", ""), p["path"]}
            up = p.get("upload", {})
            words |= {str(up.get("modrinth", "")), str(up.get("curseforge", ""))}
    except Problem:
        pass
    plain = {"root", "user", "owner", "admin", "runner", "mod", "demo"}
    return sorted(w for w in words if len(w) >= 4 and w.lower() not in plain)


def main():
    def git(*a):
        return subprocess.run(["git", "-C", str(REPO)] + list(a), capture_output=True).stdout.decode("utf-8", "replace")
    texts = {}
    for name in git("ls-files", "-co", "--exclude-standard").splitlines():
        f = REPO / name
        if f.is_file():
            texts[name] = name + "\n" + f.read_bytes().decode("utf-8", "replace")
    texts["commits not pushed yet"] = git("log", "--format=%an %B", "@{u}..HEAD") + \
        git("log", "-p", "--format=", "@{u}..HEAD", "--", ".", ":!manager/private.py")   # its own patterns would match
    words, bad = personal_words(), 0
    for name, text in texts.items():
        for what, pattern in PATTERNS.items():
            for m in re.finditer(pattern, text):
                if name == "manager/private.py":
                    continue
                print("%s: %s: %s..." % (name, what, m.group(0)[:12]))
                bad += 1
        for w in words:
            if w.lower() in text.lower():
                print("%s: a personal name or id (%s...)" % (name, w[:4]))
                bad += 1
    print("Checked %d files against %d names. %s" % (len(texts) - 1, len(words), "DON'T PUSH." if bad else "Nothing personal found."))
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
