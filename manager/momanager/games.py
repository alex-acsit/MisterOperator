"""Game files: names, years, makers, genres, screenshots and kiosk art.

Works on copies. The originals are never written to.
"""
import csv
import gzip
import html
import io
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request

from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
EXTS = (".mra", ".mgl")
ART_W, ART_H, ART_BG = 100, 75, (18, 21, 44)      # same as the kiosk's make_art.py
IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".bmp", ".gif", ".webp")

# ---------------------------------------------------------------- genres
RULES = [(re.compile(rx), g) for rx, g in [
    (r"^Fighter / (Versus|3D|Misc\.)", "Fighting"),
    (r"^Fighter /", "Beat 'em Up"),
    (r"^Platform / Shooter", "Run & Gun"),
    (r"^Shooter / Walking", "Run & Gun"),
    (r"^Platform /|^Climbing /|^Misc\. / Jump and Bounce", "Platformer"),
    (r"^Shooter / (Flying|Misc\. (Horizontal|Vertical)|Driving|Gallery)", "Shmup"),
    (r"^Shooter / (Gun|3rd Person)", "Gun & Gallery"),
    (r"^Shooter /", "Shooter"),
    (r"^Driving /", "Racing"),
    (r"^Sports /", "Sports"),
    (r"Ball & Paddle|^Arcade / Pinball", "Breakout & Paddle"),
    (r"Maze /", "Maze"),
    (r"^Puzzle /|^Tabletop / (Othello|Shanghai)", "Puzzle"),
    (r"^Quiz /", "Quiz"),
    (r"^Tabletop / Mahjong", "Mahjong"),
    (r"^Tabletop /|^Gambling /|^Slot Machine|^Medal Game|^Redemption", "Casino & Cards"),
    (r"^Music Game|^Music /", "Rhythm"),
    (r"^MultiGame|^Multiplay|^Misc\. / Mini-Games", "Compilation"),
]]
# Titles whose usual genre differs from MAME's list
BY_TITLE = {
    "Beat 'em Up": ["Altered Beast", "Bad Dudes vs. Dragonninja", "China Gate", "Crude Buster", "Kung-Fu Taikun",
                    "Vigilante", "Spider-Man - The Videogame", "Michael Jackson's Moonwalker", "The Lord of King",
                    "Trio The Punch", "Rampage", "Rampage - World Tour", "Rampage World Tour", "Trojan", "Kicker",
                    "Express Raider", "Western Express"],
    "Platformer": ["Wonder Boy", "Wonder Boy in Monster Land", "Toki", "Caveman Ninja", "Elevator Action",
                   "Magical Cat Adventure", "TeddyBoy Blues", "Psycho-Nics Oscar", "Ninjakun",
                   "Ninjakun Majou No Bouken", "Ninja-Kid II", "Willow", "Wiz", "Donggul Donggul Haerong",
                   "Spark Man", "Mega Man III", "J. J. Squawkers", "Bonze Adventure", "Thunder Hoop",
                   "Magician Lord", "Shadowland", "Bonanza Bros", "Toki no Senshi - Chrono Soldier",
                   # not in MAME's list
                   "Chuckie Egg", "Clockwork Aquario", "Fix-It Felix Jr.", "Pac-Manic Miner"],
    "Shooter": ["Mighty! Pang", "Pooyan", "Computer Space"],
    "Shmup": ["Sasuke Vs. Commander", "Ironclad", "TwinBee"],
    "Gun & Gallery": ["Cabal PGM"],
    "Breakout & Paddle": ["Hypernoid"],
    "Fighting": ["Last Blade, The", "Pae Wang Jeon Seol", "Samurai Shodown V Perfect",
                 "Street Fighter II' Champion Re-Edit", "Street Fighter II' Special Champion Edition",
                 "The Eye of Typhoon - Tsunami Edition", "Street Fighter Zero"],
    "Maze": ["Mr. Do Nightmare", "Pacu Pacu", "Pollen Angel"],
    "Sports": ["Tecmo World Soccer '96", "NBA Jam Tournament Edition SE"],
    "Puzzle": ["Puzzle & Action_ Sando-R", "Puzzle & Action- Sando-R", "Treasure of the Caribbean"],
    "Casino & Cards": ["Solitaire"], "Racing": ["Space Race"], "Run & Gun": ["Xeno Crisis"],
}
TITLE_GENRE = {t.lower(): g for g, ts in BY_TITLE.items() for t in ts}
TITLE_GENRE["tenchi wo kurau ii sekiheki no tatakai"] = "Beat 'em Up"
GENRES = sorted({g for _, g in RULES} | {"Misc"})

STOP = {"the", "of", "and", "a", "vs", "no", "de", "set", "world", "japan", "us", "usa", "europe", "ver", "rev",
        "version"}
# loose picture matches that are a different game with the same name
WRONG_ART = {"star wars (sega, us)", "tank"}


def esc(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def norm(x):
    return re.sub(r"[^a-z0-9]", "", html.unescape(x).lower())


def bare(x):
    """The title without its bracketed parts."""
    return re.sub(r"\s*[\(\[].*", "", x).strip()


def words(x):
    return {w for w in re.findall(r"[a-z0-9]+", html.unescape(x).lower()) if len(w) > 1 and w not in STOP}


def stem_of(path):
    return os.path.splitext(os.path.basename(path))[0]


def lr_name(x):
    """The file name libretro uses for a title."""
    return re.sub(r'[&*/:`<>?\\|"]', "_", x)


class GameData:
    """MAME's titles, years, makers, rotation and genres, and the list of screenshots."""

    def __init__(self, path=os.path.join(HERE, "gamedata.json.gz")):
        with gzip.open(path, "rb") as f:
            d = json.load(f)
        self.built = d["built"]
        self.mame = d["mame"]            # set: [title, year, maker, parent, rotation, 1, genre]
        self.byname = {}
        for k, v in self.mame.items():
            if not v[3] or v[3] not in self.mame or "BIOS" in self.mame[v[3]][0]:
                self.byname.setdefault(norm(re.sub(r"\s*[\(\[][^\)\]]*[\)\]]", "", v[0])), []).append(k)
        self.snaps = []
        for repo, names in d["snaps"].items():
            nm, bs = {}, {}
            for n in names:
                nm.setdefault(norm(n), n)
                bs.setdefault(norm(bare(n)), n)
            self.snaps.append((repo, set(names), nm, bs))

    # -- which MAME set is this file? -------------------------------------------------
    def identify(self, path, body, setname):
        if setname in self.mame:
            return setname, True
        for c in re.findall(r'zip="([^"]+)"', body) + re.findall(r'path="([^"]+)"', body):
            for z in c.split("|"):
                b = re.sub(r"\.(zip|7z)$", "", z.replace("\\", "/").rsplit("/", 1)[-1], flags=re.I)
                v = self.mame.get(b)
                if v and "BIOS" not in v[0] and words(stem_of(path)) & words(v[0]):
                    return b, False
        if setname.lower() in self.mame:
            return setname.lower(), False
        ks = self.byname.get(norm(re.sub(r"\s*[\(\[][^\)\]]*[\)\]]", "", stem_of(path))), [])
        return (ks[0], False) if len(ks) == 1 else (None, False)

    def genre(self, path, key):
        t = bare(stem_of(path)).lower()
        if t in TITLE_GENRE:
            return TITLE_GENRE[t]
        c = self.mame[key][6] if key else ""
        if key and not c and self.mame[key][3] in self.mame:
            c = self.mame[self.mame[key][3]][6]
        c = c.replace(" * Mature *", "").replace("TTL * ", "")
        for rx, g in RULES:
            if rx.search(c):
                return g
        return "Misc"

    def find_snap(self, path, key, title):
        """(repo, picture name) for a game, or None."""
        stem = stem_of(path)
        if stem.lower() in WRONG_ART:
            return None
        c = []
        if key:
            c.append(self.mame[key][0])
            if self.mame[key][3] in self.mame and "BIOS" not in self.mame[self.mame[key][3]][0]:
                c.append(self.mame[self.mame[key][3]][0])
        full = [x for x in c + [title, stem] if x]
        for repo, ex, _, _ in self.snaps:
            for x in full:
                if lr_name(x) in ex:
                    return repo, lr_name(x)
        for repo, _, nm, _ in self.snaps:
            for x in full:
                if norm(x) in nm:
                    return repo, nm[norm(x)]
        for repo, _, _, bs in self.snaps:
            for x in [title, stem] + c[:1]:
                k = norm(bare(x)) if x else ""
                if k and k in bs:
                    return repo, bs[k]
        return None


# ---------------------------------------------------------------- editing the files
def find_tag(t, name):
    return re.search(r"<%s\b[^>]*?(?:/>|>(.*?)</%s\s*>)" % (name, name), t, re.S)


def tag_text(t, name):
    m = find_tag(t, name)
    return html.unescape(m.group(1) or "").strip() if m else ""


def set_tag(t, name, val, overwrite, indent, log, after=0):
    m = find_tag(t, name)
    new = "<%s>%s</%s>" % (name, esc(val), name)
    if m:
        cur = html.unescape(m.group(1) or "").strip()
        if (overwrite and cur != val) or (not cur and val):
            t = t[:m.start()] + new + t[m.end():]
            log.append("%s: %s \u2192 %s" % (name, cur or "(blank)", val))
        return t
    log.append("%s added: %s" % (name, val))
    return t[:after] + indent + new + t[after:]


def is_hack(path, title):
    f, d = os.path.basename(path).lower(), title.lower()
    return bool(re.search(r"\[hb\]|hack|unl\.|visibility mod|trainer|patch", f)) or ("bootleg" in f and "bootleg" not in d)


def update_text(data, path, text, do_names=True, do_genre=True):
    """(new text, info) for one .mra/.mgl. Only the description tags change."""
    root = "misterromdescription" if path.lower().endswith(".mra") else "mistergamedescription"
    rm = re.search(r"<%s\b[^>]*>" % root, text)
    info = {"set": None, "how": "not a game file", "genre": "", "title": stem_of(path), "changes": []}
    if not rm:
        return text, info
    head, body = text[:rm.end()], text[rm.end():]
    key, exact = data.identify(path, body, tag_text(body, "setname"))
    info["set"], info["how"] = key, ("MAME set" if exact else "ROM or title") if key else "not in MAME"
    nl = "\r\n" if "\r\n" in text else "\n"
    im = re.search(r"\n([ \t]+)<", body)
    ind = nl + (im.group(1) if im else "\t")
    log = info["changes"]
    if key and do_names:
        title, year, maker, _, rot = data.mame[key][:5]
        for n, v, over in (("rotation", rot, False), ("manufacturer", maker, exact), ("year", year, exact),
                           ("name", title, exact and not is_hack(path, title))):
            if v:
                body = set_tag(body, n, v, over, ind, log)
    if do_genre:
        info["genre"] = data.genre(path, key)
        r = find_tag(body, "rotation")
        body = set_tag(body, "category", info["genre"], True, ind, log, r.end() if r else 0)
    else:
        info["genre"] = tag_text(body, "category")
    info["title"] = tag_text(body, "name") or stem_of(path)
    return head + body, info


def update_bytes(data, path, raw, **kw):
    bom = raw.startswith(b"\xef\xbb\xbf")
    t, info = update_text(data, path, raw.decode("utf-8-sig", errors="surrogateescape"), **kw)
    out = t.encode("utf-8", errors="surrogateescape")
    return (b"\xef\xbb\xbf" + out if bom else out), info


# ---------------------------------------------------------------- pictures
RAW = "https://raw.githubusercontent.com/libretro-thumbnails/%s/master/Named_Snaps/%s.png"
MIRROR = "https://thumbnails.libretro.com/%s/Named_Snaps/%s.png"
MIRROR_DIR = {"MAME": "MAME", "FBNeo_-_Arcade_Games": "FBNeo%20-%20Arcade%20Games"}


def fetch(url, timeout=30):
    req = urllib.request.Request(url, headers={"User-Agent": "MisterOperator-Manager"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def download_snap(repo, name):
    """PNG bytes of a screenshot. Raises OSError if it can't be fetched."""
    err = None
    for url in (RAW % (repo, urllib.parse.quote(name)), MIRROR % (MIRROR_DIR[repo], urllib.parse.quote(name))):
        try:
            b = fetch(url)
            if b[:8] == b"\x89PNG\r\n\x1a\n":
                return b
            if len(b) < 300 and b.strip().endswith(b".png"):       # a link to another picture
                other = b.decode("utf-8", "replace").strip().rsplit("/", 1)[-1][:-4]
                b = fetch(RAW % (repo, urllib.parse.quote(other)))
                if b[:8] == b"\x89PNG\r\n\x1a\n":
                    return b
            err = OSError("not a picture")
        except (urllib.error.URLError, OSError) as e:
            err = e
    raise OSError(str(err))


def make_art(src, dst):
    """A picture as the kiosk's 100x75 raw RGB file (identical to tools/make_art.py)."""
    img = Image.open(io.BytesIO(src) if isinstance(src, bytes) else src).convert("RGB")
    img.thumbnail((ART_W, ART_H), Image.LANCZOS)
    canvas = Image.new("RGB", (ART_W, ART_H), ART_BG)
    canvas.paste(img, ((ART_W - img.width) // 2, (ART_H - img.height) // 2))
    with open(dst, "wb") as f:
        f.write(canvas.tobytes())


# ---------------------------------------------------------------- the whole job
def list_games(folder, subfolders=False, skip=None):
    """Relative paths of the .mra/.mgl files in a folder."""
    out = []
    skip = os.path.normcase(os.path.abspath(skip)) if skip else None
    for dp, dns, fns in os.walk(folder):
        if skip:
            dns[:] = [d for d in dns if os.path.normcase(os.path.abspath(os.path.join(dp, d))) != skip]
        if not subfolders:
            dns[:] = []
        dns.sort(key=str.lower)
        out += [os.path.relpath(os.path.join(dp, f), folder) for f in fns if f.lower().endswith(EXTS)]
    return sorted(out, key=str.lower)


def process_folder(data, src, dst, names=True, genres=True, pictures=True, subfolders=False,
                   progress=lambda i, n, row: None, stop=lambda: False):
    """Write <dst>/Games, <dst>/Images, <dst>/art and Changes.csv. Returns the rows."""
    files = list_games(src, subfolders, skip=dst)
    gdir, idir, adir = (os.path.join(dst, d) for d in ("Games", "Images", "art"))
    if os.path.normcase(os.path.abspath(src)) == os.path.normcase(os.path.abspath(gdir)):
        raise ValueError("The games folder is the output's own Games folder. Choose the original games.")
    os.makedirs(gdir, exist_ok=True)
    if pictures:
        os.makedirs(idir, exist_ok=True)
        os.makedirs(adir, exist_ok=True)
    rows, offline = [], 0
    for i, rel in enumerate(files, 1):
        if stop():
            break
        path = os.path.join(src, rel)
        row = {"file": rel, "picture": "", "changes": [], "genre": "", "title": stem_of(rel), "how": "", "error": ""}
        try:
            with open(path, "rb") as f:
                raw = f.read()
            new, info = update_bytes(data, path, raw, do_names=names, do_genre=genres)
            row.update(title=info["title"], genre=info["genre"], how=info["how"], changes=info["changes"])
            out = os.path.join(gdir, rel)
            os.makedirs(os.path.dirname(out), exist_ok=True)
            with open(out, "wb") as f:
                f.write(new)
            if pictures:
                stem = stem_of(rel)
                have = [os.path.join(idir, stem + e) for e in IMAGE_EXTS if os.path.exists(os.path.join(idir, stem + e))]
                if have:
                    make_art(have[0], os.path.join(adir, stem + ".rgb"))
                    row["picture"] = "yours / already there"
                else:
                    s = data.find_snap(path, info["set"], info["title"])
                    if not s:
                        row["picture"] = "none found"
                    elif offline >= 5:
                        row["picture"] = "no internet"
                    else:
                        try:
                            png = download_snap(*s)
                            offline = 0
                            with open(os.path.join(idir, stem + ".png"), "wb") as f:
                                f.write(png)
                            make_art(png, os.path.join(adir, stem + ".rgb"))
                            row["picture"] = "downloaded"
                        except OSError as e:
                            offline += 1
                            row["picture"] = "download failed"
                            row["error"] = str(e)
        except Exception as e:                              # one bad file never stops the rest
            row["error"] = str(e) or repr(e)
        rows.append(row)
        progress(i, len(files), row)
    with open(os.path.join(dst, "Changes.csv"), "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["File", "Name", "Genre", "Picture", "Matched by", "Changes", "Problem"])
        for r in rows:
            w.writerow([r["file"], r["title"], r["genre"], r["picture"], r["how"], "; ".join(r["changes"]), r["error"]])
    return rows
