"""MisterOperator: keep the slot games' files in memory.

Reading a file leaves a copy in Linux's file cache, and the MiSTer main program
reads cores and ROMs through that cache. So once every slot game's files have
been read, switching games no longer waits for the SD card (or USB drive, or
network share). Linux drops cached files by itself if it needs the memory, so
this can't starve anything; reading them again puts them back.
"""

import os
import re
import time

FAT = "/media/fat"
MEDIA = "/media"
RESERVE = 96 << 20        # leave at least this much memory alone
CHUNK = 1 << 20


def _read_text(path):
    try:
        with open(path, "rb") as f:
            return f.read(1 << 20).decode("utf-8", "replace")
    except OSError:
        return ""


def _unescape(s):
    for a, b in (("&lt;", "<"), ("&gt;", ">"), ("&quot;", '"'), ("&apos;", "'"), ("&amp;", "&")):
        s = s.replace(a, b)
    return s


def roots():
    """Where games may live, in the order the MiSTer main program looks."""
    out = []
    for base in [os.path.join(MEDIA, "usb%d" % i) for i in range(6)] + [
            os.path.join(MEDIA, "network"), os.path.join(FAT, "cifs"), FAT]:
        out += [base, os.path.join(base, "games")]
    return out


def find_rbf(folder, name):
    """The newest NAME.rbf, NAME_date.rbf or Arcade-NAME_date.rbf in a folder."""
    try:
        files = os.listdir(folder)
    except OSError:
        return None
    pat = re.compile(r"^(Arcade-)?%s[._].*$" % re.escape(name), re.I)
    hits = [f for f in files if f.lower().endswith(".rbf") and pat.match(f)]
    return os.path.join(folder, max(hits)) if hits else None


def _with_zip(path):
    """The file on disk: for games.zip/file.neo that's games.zip."""
    m = re.match(r"(.*?\.zip)/", path, re.I)
    return m.group(1) if m else path


def _files(path):
    """[path], or the files in it if it's a folder (unpacked NeoGeo sets)."""
    if os.path.isfile(path):
        return [path]
    if os.path.isdir(path):
        return [f for f in (os.path.join(path, n) for n in sorted(os.listdir(path))) if os.path.isfile(f)]
    return []


def game_files(path):
    """The core and ROM files an .mra or .mgl loads (those that can be found)."""
    text = re.sub(r"<!--.*?-->", "", _read_text(path), flags=re.S)
    m = re.search(r"<rbf\b[^>]*>\s*(.*?)\s*</rbf>", text, re.I | re.S)
    rbf = _unescape(m.group(1)) if m else ""
    out = []
    if path.lower().endswith(".mgl"):
        core = find_rbf(os.path.join(FAT, os.path.dirname(rbf)), os.path.basename(rbf)) if rbf else None
        out += [core] if core else []
        home = re.sub(r"_\d{8}$", "", os.path.basename(rbf))
        for p in re.findall(r"<file\b[^>]*?\bpath\s*=\s*\"([^\"]*)\"", text, re.I):
            p = _with_zip(_unescape(p))
            tries = [p] if p.startswith("/") else (
                [os.path.normpath(os.path.join(r, home, p)) for r in roots()]
                + [os.path.join(r, re.sub(r"^(\.\./)+", "", p)) for r in roots()])
            for t in tries:
                found = _files(t)
                if found:
                    out += found
                    break
    else:
        # cores are in <folder starting with _>/cores, whatever sub-folder the .mra is in
        m = re.match(r"(.*?/_[^/]*)/", path)
        core = find_rbf(os.path.join(m.group(1) if m else FAT, "cores"), rbf) if rbf else None
        out += [core] if core else []
        zips = []
        for z in re.findall(r"\bzip\s*=\s*\"([^\"]*)\"", text, re.I):
            for name in _unescape(z).split("|"):
                if name.strip() and name.strip() not in zips:
                    zips.append(name.strip())
        for z in zips:
            for r in roots():
                t = r + z if z.startswith("/") else os.path.join(r, "mame", z)
                if os.path.isfile(t):
                    out.append(t)
                    break
    return out


def available_memory():
    m = re.search(r"^MemAvailable:\s*(\d+) kB", _read_text("/proc/meminfo"), re.M)
    return int(m.group(1)) << 10 if m else 0


def warm(paths, busy=lambda: False, memory=None):
    """Read the games' files into the file cache, first game first. Waits while
    busy() (a game is loading and needs the SD card itself).
    Returns (games fully read, bytes, games left out for lack of memory)."""
    budget = (available_memory() if memory is None else memory) - RESERVE
    seen, total, done, skipped = set(), 0, 0, 0
    for path in paths:
        files = [f for f in game_files(path) if f not in seen]
        try:
            size = sum(os.path.getsize(f) for f in files)
        except OSError:
            continue
        if total + size > budget:
            skipped += 1
            continue
        for name in files:
            try:
                with open(name, "rb", buffering=0) as f:
                    while f.read(CHUNK):
                        while busy():
                            time.sleep(0.2)
            except OSError:
                pass
            seen.add(name)
        total += size
        done += 1
    return done, total, skipped
