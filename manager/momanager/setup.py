"""Putting MiSTer and MisterOperator on a card or cabinet, and changing settings."""
import hashlib
import io
import json
import os
import re
import secrets
import urllib.error
import urllib.request
import zipfile

from .games import EXTS, list_games

UA = {"User-Agent": "MisterOperator-Manager"}
KIOSK_REPO = "alex-acsit/MisterOperator"
SD_REPO = "MiSTer-devel/SD-Installer-Win64_MiSTer"
SD_FALLBACK = ["release_20261203.7z.001", "release_20261203.7z.002"]
STARTUP_MARK = "# Arcade Kiosk"
GAME_LIST = "arcade_kiosk/my_games.txt"


class SetupError(Exception):
    pass


def cache_dir():
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache")
    d = os.path.join(base, "MisterOperator Manager")
    os.makedirs(d, exist_ok=True)
    return d


def download(url, dst, progress=lambda done, total: None, stop=lambda: False):
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=40) as r:
            total, done = int(r.headers.get("Content-Length") or 0), 0
            with open(dst + ".part", "wb") as f:
                while True:
                    if stop():
                        raise SetupError("Stopped.")
                    d = r.read(1 << 18)
                    if not d:
                        break
                    f.write(d)
                    done += len(d)
                    progress(done, total)
        if total and done != total:
            raise SetupError("The download was cut short. Try again.")
        os.replace(dst + ".part", dst)
    except (urllib.error.URLError, OSError) as e:
        raise SetupError("Can't download %s (%s). Check this computer's internet connection." % (url.rsplit("/", 1)[-1], e))


# ---------------------------------------------------------------- the MiSTer release
def pick_release(names):
    """The parts of the newest release_YYYYMMDD.7z in a list of file names."""
    found = {}
    for n in names:
        m = re.match(r"^release_(\d{8})\.7z(?:\.(\d{3}))?$", n)
        if m:
            found.setdefault(m.group(1), []).append(n)
    return sorted(found[max(found)]) if found else []


def mister_files(progress=lambda p, m: None, stop=lambda: False):
    """Folder with the newest official MiSTer card files (MiSTer, menu.rbf, linux/...)."""
    import py7zr
    try:
        with urllib.request.urlopen(urllib.request.Request("https://api.github.com/repos/%s/contents/" % SD_REPO,
                                                           headers=UA), timeout=20) as r:
            parts = pick_release([x["name"] for x in json.load(r)]) or SD_FALLBACK
    except (urllib.error.URLError, OSError, ValueError, KeyError, TypeError):
        parts = SD_FALLBACK
    tag = parts[0].split(".")[0]
    out = os.path.join(cache_dir(), tag)
    if os.path.exists(os.path.join(out, "complete")):
        return os.path.join(out, "files")
    got = []
    for i, n in enumerate(parts):
        p = os.path.join(cache_dir(), n)
        if not os.path.exists(p):
            download("https://raw.githubusercontent.com/%s/master/%s" % (SD_REPO, n), p,
                     lambda d, t: progress((i + (d / t if t else 0)) / len(parts) * 0.6,
                                           "Downloading MiSTer (%s)" % tag[8:]), stop)
        got.append(p)
    progress(0.65, "Unpacking MiSTer")
    whole = os.path.join(cache_dir(), tag + ".7z")
    if len(got) > 1:
        with open(whole, "wb") as w:
            for p in got:
                with open(p, "rb") as f:
                    while True:
                        d = f.read(1 << 20)
                        if not d:
                            break
                        w.write(d)
    try:
        with py7zr.SevenZipFile(whole) as z:
            # only files/: the Windows program beside it isn't needed
            z.extract(out, targets=[n for n in z.getnames() if n == "files" or n.startswith("files/")])
        for need in ("MiSTer", "menu.rbf", "linux/linux.img", "linux/uboot.img", "linux/zImage_dtb"):
            if not os.path.getsize(os.path.join(out, "files", *need.split("/"))):
                raise OSError(need + " is empty")
    except Exception as e:
        for p in got + [whole]:
            if os.path.exists(p):
                os.remove(p)
        raise SetupError("The MiSTer download is damaged (%s). Try again." % e)
    for p in set(got + [whole]):
        if os.path.exists(p):
            os.remove(p)
    open(os.path.join(out, "complete"), "w").close()
    progress(1.0, "MiSTer ready")
    return os.path.join(out, "files")


def kiosk_release():
    """(version, zip bytes) of the newest MisterOperator release."""
    try:
        with urllib.request.urlopen(urllib.request.Request("https://github.com/%s/releases/latest" % KIOSK_REPO,
                                                           headers=UA), timeout=20) as r:
            tag = r.geturl().rsplit("/", 1)[-1]
        ver = tag.lstrip("v")
        url = "https://github.com/%s/releases/download/%s/MisterOperator_v%s.zip" % (KIOSK_REPO, tag, ver)
        with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r:
            b = r.read()
        if zipfile.ZipFile(io.BytesIO(b)).testzip():
            raise SetupError("The MisterOperator download is damaged. Try again.")
        return ver, b
    except (urllib.error.URLError, OSError, zipfile.BadZipFile) as e:
        raise SetupError("Can't download MisterOperator (%s). Check this computer's internet connection." % e)


# ---------------------------------------------------------------- ini files, comments kept
def ini_get(text, key, default="", section=None):
    cur = None
    for line in text.splitlines():
        m = re.match(r"^\s*\[(.+?)\]", line)
        if m:
            cur = m.group(1).lower()
            continue
        m = re.match(r"^\s*%s\s*=\s*([^;]*)" % re.escape(key), line, re.I)
        if m and (section is None or cur == section.lower()):
            return m.group(1).strip()
    return default


def ini_set(text, key, value, section=None):
    """Change one setting, keeping comments and layout. Adds the key (and section) if missing."""
    nl = "\r\n" if "\r\n" in text else "\n"
    lines = text.splitlines()
    cur, last = None, None
    for i, line in enumerate(lines):
        m = re.match(r"^\s*\[(.+?)\]", line)
        if m:
            cur = m.group(1).lower()
        if section is not None and cur != section.lower():
            continue
        if line.strip() and not line.lstrip().startswith(";"):
            last = i
        m = re.match(r"^(\s*%s\s*=)(\s*)([^;]*?)(\s*;.*)?$" % re.escape(key), line, re.I)
        if m:
            lines[i] = m.group(1) + (m.group(2) or (" " if m.group(1).endswith(" =") else "")) + value + (m.group(4) or "")
            return nl.join(lines) + nl
    sep = " = " if section is None else "="
    if section is not None and last is None:
        lines += ["", "[%s]" % section, key + sep + value]
    else:
        lines.insert((last + 1) if last is not None else len(lines), key + sep + value)
    return nl.join(lines) + nl


def ini_items(text):
    """[(key, value, help text)] for a kiosk.ini, the help being the comment lines above."""
    out, note = [], []
    for line in text.splitlines():
        s = line.strip()
        if s.startswith(";"):
            t = s.lstrip("; ").rstrip()
            if set(t) <= {"-"}:
                note = []
            else:
                note.append(t)
        elif not s:
            note = []
        else:
            m = re.match(r"^([A-Za-z_0-9]+)\s*=\s*([^;]*)", s)
            if m:
                out.append((m.group(1), m.group(2).strip(), " ".join(note)))
    return out


# ---------------------------------------------------------------- installing
def install_mister(t, files, progress=lambda p, m: None, stop=lambda: False):
    todo = [(os.path.join(dp, f), os.path.relpath(os.path.join(dp, f), files).replace(os.sep, "/"))
            for dp, _, fs in os.walk(files) for f in fs]
    total, done = sum(os.path.getsize(a) for a, _ in todo) or 1, [0]
    for a, rel in todo:
        if stop():
            raise SetupError("Stopped.")

        def cb(n):
            done[0] += n
            progress(done[0] / total, "Copying MiSTer: %s" % rel.rsplit("/", 1)[-1])
        t.put(a, rel, cb)
    if not t.exists("linux/u-boot.txt"):                  # its own network address, as MiSTer's installers do
        b = bytearray(secrets.token_bytes(6))
        b[0] = (b[0] & 0xFC) | 2
        t.write("linux/u-boot.txt", ("ethaddr=%s\n" % ":".join("%02X" % x for x in b)).encode())
    if not t.exists("MiSTer.ini") and t.exists("MiSTer_example.ini"):
        t.write("MiSTer.ini", t.read("MiSTer_example.ini"))
    for d in ("_Arcade", "_Arcade/cores", "games/mame", "config"):
        t.mkdir(d)


def install_kiosk(t, zip_bytes):
    """Unpack the release, keeping the settings already there, and start it at boot."""
    z = zipfile.ZipFile(io.BytesIO(zip_bytes))
    old = t.read("arcade_kiosk/kiosk.ini").decode("utf-8", "replace") if t.exists("arcade_kiosk/kiosk.ini") else None
    for n in z.namelist():
        if n.endswith("/") or not n.startswith(("arcade_kiosk/", "Scripts/")) or ".." in n:
            continue
        data = z.read(n)
        if n == "arcade_kiosk/kiosk.ini" and old is not None:
            new = data.decode("utf-8")
            for k, v, _ in ini_items(old):
                new = ini_set(new, k, v)
            data = new.encode("utf-8")
        t.write(n, data)
    t.mkdir("arcade_kiosk/art")
    st = "linux/user-startup.sh"
    text = ""
    for name in (st, "linux/_user-startup.sh"):
        if t.exists(name):
            text = t.read(name).decode("utf-8", "replace")
            break
    if STARTUP_MARK not in text:
        d = "/media/fat/arcade_kiosk"
        text = (text.rstrip("\n") or "#!/bin/sh") + "\n\n%s\n[ -x %s/run.sh ] && %s/run.sh $1\n" % (STARTUP_MARK, d, d)
        t.write(st, text.encode())


def setup_mister_ini(t, crt=True, csync=False, rotate=0):
    """The lines from MiSTer_ini_additions.txt."""
    name = "MiSTer.ini"
    text = t.read(name).decode("utf-8", "replace") if t.exists(name) else "[MiSTer]\n"
    if t.exists(name) and not t.exists("MiSTer.ini.before_kiosk"):
        t.write("MiSTer.ini.before_kiosk", t.read(name))
    text = ini_set(text, "fb_terminal", "1", "MiSTer")
    text = ini_set(text, "recents", "0", "MiSTer")
    text = ini_set(text, "osd_rotate", str(rotate), "MiSTer")
    if crt:
        text = ini_set(text, "vga_scaler", "1", "menu")
        text = ini_set(text, "video_mode", "320,8,32,24,240,4,3,16,6048", "menu")
        text = ini_set(text, "composite_sync", "1" if csync else "0", "menu")
    t.write(name, text.encode("utf-8"))


def set_kiosk(t, values):
    p = "arcade_kiosk/kiosk.ini"
    text = t.read(p).decode("utf-8", "replace")
    for k, v in values.items():
        text = ini_set(text, k, v)
    t.write(p, text.encode("utf-8"))


def setup_wifi(t, ssid, password, country="AU"):
    """Save a network the way the kiosk's own Wi-Fi page does: the key, never the password."""
    if password and not 8 <= len(password) <= 63:
        raise SetupError("A Wi-Fi password has 8 to 63 characters.")
    p = "linux/wpa_supplicant.conf"
    text = t.read(p).decode("utf-8", "replace") if t.exists(p) else ""
    if "ctrl_interface" not in text:
        text = "ctrl_interface=/run/wpa_supplicant\nupdate_config=1\n" + text
    if country and not re.search(r"^\s*country=", text, re.M):
        text = re.sub(r"(update_config=1\n)", r"\1country=%s\n" % country.upper()[:2], text, count=1)
    hexid = ssid.encode("utf-8").hex()                     # hex: any character is safe in the file
    text = re.sub(r"network=\{[^}]*?ssid=%s\b[^}]*\}\n?" % hexid, "", text)
    key = "psk=%s" % hashlib.pbkdf2_hmac("sha1", password.encode(), ssid.encode(), 4096, 32).hex() if password else "key_mgmt=NONE"
    text = text.rstrip("\n") + "\n\nnetwork={\n\tssid=%s\n\tscan_ssid=1\n\t%s\n\tpriority=10\n}\n" % (hexid, key)
    t.write(p, text.encode())


# ---------------------------------------------------------------- games
def plan_games(games="", art="", roms="", subfolders=False):
    """[(source, place on the MiSTer)] and the game file names."""
    todo, names = [], []
    if games:
        for rel in list_games(games, subfolders):
            f = os.path.basename(rel)
            names.append(f)
            todo.append((os.path.join(games, rel), "_Arcade/" + f))
    if art and os.path.isdir(art):
        stems = {os.path.splitext(n)[0].lower() for n in names}
        for f in sorted(os.listdir(art)):
            if f.lower().endswith(".rgb") and (not names or os.path.splitext(f)[0].lower() in stems):
                todo.append((os.path.join(art, f), "arcade_kiosk/art/" + f))
    if roms:
        for f in sorted(os.listdir(roms)):
            if f.lower().endswith((".zip", ".7z")):
                todo.append((os.path.join(roms, f), "games/mame/" + f))
    return todo, names


def needed_roms(games_dir, names):
    """ROM zips the .mra files ask for: {zip: [games]}. Any one of zip="a|b" will do."""
    need = {}
    for n in names:
        if n.lower().endswith(".mra"):
            with open(os.path.join(games_dir, n), encoding="utf-8", errors="replace") as f:
                for z in set(re.findall(r'<rom\b[^>]*\bzip="([^"]+)"', f.read())):
                    need.setdefault(z, []).append(n)
    return need


def copy_games(t, todo, names, only_these, progress=lambda p, m: None, stop=lambda: False):
    size = sum(os.path.getsize(a) for a, _ in todo)
    if t.free() and size > t.free():
        raise SetupError("There isn't enough room: %.1f GB to copy, %.1f GB free." % (size / 1e9, t.free() / 1e9))
    done, sent = [0], 0
    for a, rel in todo:
        if stop():
            raise SetupError("Stopped. %d files were copied." % sent)

        def cb(n):
            done[0] += n
            progress(done[0] / (size or 1), "Copying %s" % rel.rsplit("/", 1)[-1])
        t.put(a, rel, cb)
        sent += 1
    if names:
        old = []
        if t.exists(GAME_LIST) and only_these:
            old = t.read(GAME_LIST).decode("utf-8", "replace").splitlines()
        if only_these:
            t.write(GAME_LIST, ("\n".join(sorted(set(old) | set(names), key=str.lower)) + "\n").encode("utf-8"))
        set_kiosk(t, {"game_list": "/media/fat/" + GAME_LIST if only_these else ""})
    return sent


def prepare(t, opt, progress=lambda p, m: None, stop=lambda: False, fresh=True):
    """Everything after formatting: MiSTer (fresh cards), the kiosk, its settings, Wi-Fi and games."""
    notes = []
    if fresh:
        install_mister(t, opt["mister_files"], lambda p, m: progress(0.6 * p, m), stop)
    progress(0.62, "Installing MisterOperator")
    install_kiosk(t, opt["kiosk_zip"])
    vert = {"yoko": 0, "tate_cw": 1, "tate_ccw": 2}[opt["screen"]]
    setup_mister_ini(t, opt["crt"], opt["csync"], vert)
    vals = {"screen": opt["screen"], "title": opt["title"] or "ARCADE", "orientation": "vertical" if vert else "all"}
    if opt["remote"]:
        vals.update(remote="1", remote_pin=opt["pin"])
    if opt.get("country"):
        vals["wifi_country"] = opt["country"].upper()[:2]
    set_kiosk(t, vals)
    if opt.get("ssid"):
        setup_wifi(t, opt["ssid"], opt.get("password", ""), opt.get("country", "AU"))
    todo, names = plan_games(opt.get("games", ""), opt.get("art", ""), opt.get("roms", ""))
    if todo:
        n = copy_games(t, todo, names, opt.get("only_these", True), lambda p, m: progress(0.65 + 0.33 * p, m), stop)
        notes.append("%d files copied (%d games)" % (n, len(names)))
    progress(1.0, "Done")
    return notes
