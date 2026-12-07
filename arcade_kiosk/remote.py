"""MisterOperator: web remote control.

A small web server inside the kiosk (standard library only), for a phone or
tablet on the same network: see what's happening, quit the game, add credits,
change the volume, choose and start a game, lock or unlock the cabinet.

Safety:
  - It's off unless remote = 1 (REMOTE CONTROL in the operator menu).
  - Every request but the login page needs the PIN (remote_pin, or one the
    kiosk makes up), after which the phone keeps a session cookie. Five wrong
    PINs from one address lock that address out for a minute.
  - Requests are only queued here. The kiosk's main loop carries them out,
    exactly as if the operator had pressed the buttons, so nothing here touches
    the game list, the screen or the controllers directly.

Also here: a QR code encoder (so the operator menu can show a code to scan)
and a PNG writer (box art for the phone).
"""

import hashlib
import json
import os
import queue
import random
import re
import secrets
import socket
import struct
import threading
import time
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

HERE = os.path.dirname(os.path.abspath(__file__))
WEB_DIR = os.path.join(HERE, "remote")
SESSION_DAYS = 30


# ---------------------------------------------------------------------------
# QR codes (byte mode, error correction level M, versions 1-10)
# ---------------------------------------------------------------------------
_ECC_M = [-1, 10, 16, 26, 18, 24, 16, 18, 22, 22, 26]     # EC codewords per block
_BLOCKS_M = [-1, 1, 1, 1, 2, 2, 4, 4, 4, 5, 5]            # number of blocks


def _raw_modules(ver):
    r = (16 * ver + 128) * ver + 64
    if ver >= 2:
        n = ver // 7 + 2
        r -= (25 * n - 10) * n - 55
        if ver >= 7:
            r -= 36
    return r


def _data_codewords(ver):
    return _raw_modules(ver) // 8 - _ECC_M[ver] * _BLOCKS_M[ver]


def _gf_mul(x, y):
    z = 0
    for i in reversed(range(8)):
        z = (z << 1) ^ ((z >> 7) * 0x11D)
        z ^= ((y >> i) & 1) * x
    return z & 0xFF


def _rs_divisor(degree):
    result = [0] * (degree - 1) + [1]
    root = 1
    for _ in range(degree):
        for j in range(degree):
            result[j] = _gf_mul(result[j], root)
            if j + 1 < degree:
                result[j] ^= result[j + 1]
        root = _gf_mul(root, 0x02)
    return result


def _rs_remainder(data, divisor):
    result = [0] * len(divisor)
    for b in data:
        factor = b ^ result.pop(0)
        result.append(0)
        for i, coef in enumerate(divisor):
            result[i] ^= _gf_mul(coef, factor)
    return result


def _align_positions(ver, size):
    if ver == 1:
        return []
    n = ver // 7 + 2
    step = (ver * 4 + n * 2 + 1) // (n * 2 - 2) * 2
    result = [6]
    for i in range(n - 1):
        result.insert(1, size - 7 - i * step)
    return result


def qr_matrix(text):
    """The modules of a QR code for text: a list of rows of booleans (True = dark)."""
    data = text.encode("utf-8")
    for ver in range(1, 11):
        cc_bits = 8 if ver < 10 else 16
        if 4 + cc_bits + 8 * len(data) <= _data_codewords(ver) * 8:
            break
    else:
        raise ValueError("text too long for a QR code here")
    cc_bits = 8 if ver < 10 else 16
    cap = _data_codewords(ver) * 8
    bits = []

    def put(val, n):
        for i in reversed(range(n)):
            bits.append((val >> i) & 1)
    put(0x4, 4)
    put(len(data), cc_bits)
    for b in data:
        put(b, 8)
    put(0, min(4, cap - len(bits)))
    put(0, (8 - len(bits) % 8) % 8)
    pad = 0xEC
    while len(bits) < cap:
        put(pad, 8)
        pad ^= 0xEC ^ 0x11
    codewords = [int("".join(map(str, bits[i:i + 8])), 2) for i in range(0, len(bits), 8)]

    # error correction, split into blocks and interleaved
    nblocks, eclen = _BLOCKS_M[ver], _ECC_M[ver]
    raw = _raw_modules(ver) // 8
    nshort = nblocks - raw % nblocks
    shortlen = raw // nblocks
    div = _rs_divisor(eclen)
    blocks, k = [], 0
    for i in range(nblocks):
        dat = codewords[k:k + shortlen - eclen + (0 if i < nshort else 1)]
        k += len(dat)
        ecc = _rs_remainder(dat, div)
        if i < nshort:
            dat = dat + [0]
        blocks.append(dat + ecc)
    final = []
    for i in range(len(blocks[0])):
        for j, blk in enumerate(blocks):
            if i != shortlen - eclen or j >= nshort:
                final.append(blk[i])

    size = ver * 4 + 17
    mod = [[False] * size for _ in range(size)]
    fn = [[False] * size for _ in range(size)]

    def setf(x, y, dark):
        mod[y][x] = dark
        fn[y][x] = True

    for i in range(size):                      # timing patterns
        setf(6, i, i % 2 == 0)
        setf(i, 6, i % 2 == 0)
    for cx, cy in ((3, 3), (size - 4, 3), (3, size - 4)):  # finders + separators
        for dy in range(-4, 5):
            for dx in range(-4, 5):
                x, y = cx + dx, cy + dy
                if 0 <= x < size and 0 <= y < size:
                    d = max(abs(dx), abs(dy))
                    setf(x, y, d not in (2, 4))
    al = _align_positions(ver, size)
    for i, ax in enumerate(al):
        for j, ay in enumerate(al):
            if (i == 0 and j == 0) or (i == 0 and j == len(al) - 1) or (i == len(al) - 1 and j == 0):
                continue
            for dy in range(-2, 3):
                for dx in range(-2, 3):
                    setf(ax + dx, ay + dy, max(abs(dx), abs(dy)) != 1)

    def draw_format(mask):
        d = (0 << 3) | mask                   # level M = 0b00
        rem = d
        for _ in range(10):
            rem = (rem << 1) ^ ((rem >> 9) * 0x537)
        b = ((d << 10) | rem) ^ 0x5412

        def bit(i):
            return (b >> i) & 1 == 1
        for i in range(6):
            setf(8, i, bit(i))
        setf(8, 7, bit(6))
        setf(8, 8, bit(7))
        setf(7, 8, bit(8))
        for i in range(9, 15):
            setf(14 - i, 8, bit(i))
        for i in range(8):
            setf(size - 1 - i, 8, bit(i))
        for i in range(8, 15):
            setf(8, size - 15 + i, bit(i))
        setf(8, size - 8, True)

    draw_format(0)                             # reserve the format areas
    if ver >= 7:
        rem = ver
        for _ in range(12):
            rem = (rem << 1) ^ ((rem >> 11) * 0x1F25)
        b = (ver << 12) | rem
        for i in range(18):
            dark = (b >> i) & 1 == 1
            a, c = size - 11 + i % 3, i // 3
            setf(a, c, dark)
            setf(c, a, dark)

    i = 0
    right = size - 1
    while right >= 1:
        if right == 6:
            right = 5
        for vert in range(size):
            for j in range(2):
                x = right - j
                up = ((right + 1) & 2) == 0
                y = size - 1 - vert if up else vert
                if not fn[y][x] and i < len(final) * 8:
                    mod[y][x] = (final[i >> 3] >> (7 - (i & 7))) & 1 == 1
                    i += 1
        right -= 2

    masks = (lambda x, y: (x + y) % 2 == 0, lambda x, y: y % 2 == 0, lambda x, y: x % 3 == 0,
             lambda x, y: (x + y) % 3 == 0, lambda x, y: (x // 3 + y // 2) % 2 == 0,
             lambda x, y: x * y % 2 + x * y % 3 == 0, lambda x, y: (x * y % 2 + x * y % 3) % 2 == 0,
             lambda x, y: ((x + y) % 2 + x * y % 3) % 2 == 0)

    def apply(m):
        f = masks[m]
        for y in range(size):
            for x in range(size):
                if not fn[y][x] and f(x, y):
                    mod[y][x] = not mod[y][x]

    def penalty():
        p = 0
        for grid in (mod, list(map(list, zip(*mod)))):
            for row in grid:
                run, prev = 0, None
                for v in row:
                    if v == prev:
                        run += 1
                    else:
                        if run >= 5:
                            p += run - 2
                        run, prev = 1, v
                if run >= 5:
                    p += run - 2
                s = "".join("1" if v else "0" for v in row)
                p += 40 * (s.count("1011101") and (s.count("00001011101") + s.count("10111010000")))
        for y in range(size - 1):
            for x in range(size - 1):
                if mod[y][x] == mod[y][x + 1] == mod[y + 1][x] == mod[y + 1][x + 1]:
                    p += 3
        dark = sum(v for row in mod for v in row)
        p += abs(dark * 20 - size * size * 10) // (size * size) * 10
        return p

    best, best_p = 0, None
    for m in range(8):
        apply(m)
        draw_format(m)
        pen = penalty()
        if best_p is None or pen < best_p:
            best, best_p = m, pen
        apply(m)                               # undo (XOR)
    apply(best)
    draw_format(best)
    return mod


# ---------------------------------------------------------------------------
# PNG (box art for the phone)
# ---------------------------------------------------------------------------
def png_rgb(w, h, rgb):
    """A PNG file from raw RGB bytes."""
    rows = b"".join(b"\x00" + rgb[y * w * 3:(y + 1) * w * 3] for y in range(h))

    def chunk(kind, body):
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) +
            chunk(b"IDAT", zlib.compress(rows, 6)) + chunk(b"IEND", b""))


# ---------------------------------------------------------------------------
# Network
# ---------------------------------------------------------------------------
def local_ip():
    """The address other devices on the network reach the MiSTer at ('' if none)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))        # no packet is sent
        ip = s.getsockname()[0]
        return "" if ip.startswith("127.") else ip
    except OSError:
        return ""
    finally:
        s.close()


def make_pin():
    return "%06d" % random.SystemRandom().randrange(1000000)


# ---------------------------------------------------------------------------
# The server
# ---------------------------------------------------------------------------
class Remote:
    """Owns the web server thread and the queue of requests for the kiosk.

    The kiosk calls snapshot_update() and process() from its main loop; the web
    server only reads the latest snapshot and adds to the queue."""

    def __init__(self, kiosk, port, pin, log, tokens=None):
        self.k, self.port, self.pin, self.log = kiosk, int(port), str(pin), log
        self.requests = queue.Queue()
        self.snapshot = {}
        self.games = []                      # [{id, label, ...}] for the phone
        self.games_etag = ""
        self.tokens = dict(tokens or {})      # token hash -> expiry (epoch)
        self.failures = {}                    # ip -> [times of wrong PINs]
        self.httpd = None
        self.thread = None
        self.error = None

    # -- lifecycle ---------------------------------------------------------------------
    def start(self):
        handler = type("Handler", (RemoteHandler,), {"remote": self})
        try:
            self.httpd = ThreadingHTTPServer(("0.0.0.0", self.port), handler)
        except OSError as e:
            self.error = str(e)
            self.log("remote control: cannot listen on port %d: %s" % (self.port, e))
            return False
        self.httpd.daemon_threads = True
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        self.log("remote control on http://%s:%d/" % (local_ip() or "0.0.0.0", self.port))
        return True

    def stop(self):
        if self.httpd:
            self.httpd.shutdown()
            self.httpd.server_close()
            self.httpd = None
            self.log("remote control stopped")

    def url(self, with_pin=False):
        ip = local_ip()
        if not ip:
            return ""
        u = "http://%s%s/" % (ip, "" if self.port == 80 else ":%d" % self.port)
        return u + ("?pin=%s" % self.pin if with_pin else "")

    # -- sessions ----------------------------------------------------------------------
    @staticmethod
    def _hash(token):
        return hashlib.sha256(token.encode()).hexdigest()

    def check_pin(self, ip, pin):
        """A new session token for the right PIN; None (and a failure noted) otherwise.
        Raises PermissionError while the address is locked out."""
        now = time.time()
        recent = [t for t in self.failures.get(ip, []) if now - t < 60]
        self.failures[ip] = recent
        if len(recent) >= 5:
            raise PermissionError("too many tries")
        if not secrets.compare_digest(str(pin).strip(), self.pin):
            recent.append(now)
            self.log("remote control: wrong PIN from %s" % ip)
            return None
        token = secrets.token_urlsafe(24)
        self.tokens = {h: exp for h, exp in self.tokens.items() if exp > now}
        if len(self.tokens) >= 20:                      # keep the 20 newest
            for h in sorted(self.tokens, key=self.tokens.get)[:len(self.tokens) - 19]:
                del self.tokens[h]
        self.tokens[self._hash(token)] = now + SESSION_DAYS * 86400
        self.requests.put(("_save_tokens", {}, None, None))
        self.log("remote control: %s signed in" % ip)
        return token

    def valid(self, token):
        if not token:
            return False
        exp = self.tokens.get(self._hash(token))
        return bool(exp and exp > time.time())

    def forget_sessions(self):
        self.tokens = {}

    # -- requests from the phone, done by the kiosk -------------------------------------
    def ask(self, action, args, timeout=8.0):
        done = threading.Event()
        box = {}
        self.requests.put((action, args, done, box))
        if not done.wait(timeout):
            return False, "The cabinet is busy, try again"
        return box.get("ok", False), box.get("msg", "")

    def process(self):
        """Main loop: carry out queued requests (a few per call)."""
        for _ in range(8):
            try:
                action, args, done, box = self.requests.get_nowait()
            except queue.Empty:
                return
            try:
                if action == "_save_tokens":
                    self.k.remote_save_tokens(self.tokens)
                    ok, msg = True, ""
                else:
                    ok, msg = self.k.remote_action(action, args)
            except Exception as e:                       # never take the kiosk down
                self.log("remote control: %s failed: %r" % (action, e))
                ok, msg = False, "Something went wrong (see the kiosk log)"
            if box is not None:
                box["ok"], box["msg"] = ok, msg
            if done is not None:
                done.set()

    def set_games(self, games):
        self.games = games
        self.games_etag = hashlib.md5(json.dumps(games, sort_keys=True).encode()).hexdigest()[:16]


class RemoteHandler(BaseHTTPRequestHandler):
    remote = None                           # set on the subclass
    server_version = "MisterOperator"
    STATIC = {"/": ("index.html", "text/html; charset=utf-8"),
              "/index.html": ("index.html", "text/html; charset=utf-8"),
              "/mascot.svg": ("mascot.svg", "image/svg+xml"),
              "/icon.svg": ("icon.svg", "image/svg+xml"),
              "/manifest.json": ("manifest.json", "application/manifest+json")}

    def log_message(self, fmt, *args):      # keep the kiosk log tidy
        pass

    # -- helpers -------------------------------------------------------------------------
    def _send(self, code, body, ctype="application/json", headers=None):
        if isinstance(body, (dict, list)):
            body = json.dumps(body).encode()
        elif isinstance(body, str):
            body = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _token(self):
        for part in self.headers.get("Cookie", "").split(";"):
            k, _, v = part.strip().partition("=")
            if k == "mo_session":
                return v
        return ""

    def _authed(self):
        return self.remote.valid(self._token())

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > 4096:
            return None
        try:
            return json.loads(self.rfile.read(n) or b"{}")
        except ValueError:
            return None

    def _same_origin(self):
        """Refuse cross-site POSTs (another web page making the phone send them)."""
        origin = self.headers.get("Origin")
        if not origin:
            return True
        return urlparse(origin).netloc == self.headers.get("Host", "")

    # -- GET ---------------------------------------------------------------------------------
    def do_GET(self):
        u = urlparse(self.path)
        path = u.path
        if path in self.STATIC:
            name, ctype = self.STATIC[path]
            try:
                with open(os.path.join(WEB_DIR, name), "rb") as f:
                    body = f.read()
            except OSError:
                return self._send(404, {"error": "missing " + name})
            return self._send(200, body, ctype)
        if path == "/api/session":
            return self._send(200, {"signed_in": self._authed()})
        if not self._authed():
            return self._send(401, {"error": "Enter the PIN"})
        if path == "/api/status":
            return self._send(200, self.remote.snapshot)
        if path == "/api/games":
            if self.headers.get("If-None-Match") == self.remote.games_etag:
                self.send_response(304)
                self.end_headers()
                return
            return self._send(200, {"games": self.remote.games}, headers={"ETag": self.remote.games_etag})
        if path == "/api/art":
            try:
                gid = int(parse_qs(u.query).get("id", ["-1"])[0])
            except ValueError:
                gid = -1
            png = self.remote.k.remote_art(gid)
            if not png:
                return self._send(404, {"error": "no art"})
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            self.send_header("Content-Length", str(len(png)))
            self.send_header("Cache-Control", "private, max-age=86400")
            self.end_headers()
            self.wfile.write(png)
            return
        return self._send(404, {"error": "not found"})

    do_HEAD = do_GET

    # -- POST --------------------------------------------------------------------------------
    def do_POST(self):
        path = urlparse(self.path).path
        if not self._same_origin():
            return self._send(403, {"error": "cross-site request refused"})
        body = self._body()
        if body is None or not isinstance(body, dict):
            return self._send(400, {"error": "bad request"})
        ip = self.client_address[0]
        if path == "/api/login":
            try:
                token = self.remote.check_pin(ip, body.get("pin", ""))
            except PermissionError:
                return self._send(429, {"error": "Too many wrong PINs. Wait a minute."})
            if not token:
                return self._send(403, {"error": "Wrong PIN"})
            cookie = "mo_session=%s; Path=/; Max-Age=%d; HttpOnly; SameSite=Strict" % (token, SESSION_DAYS * 86400)
            return self._send(200, {"ok": True}, headers={"Set-Cookie": cookie})
        if path == "/api/logout":
            return self._send(200, {"ok": True}, headers={
                "Set-Cookie": "mo_session=; Path=/; Max-Age=0; HttpOnly; SameSite=Strict"})
        if not self._authed():
            return self._send(401, {"error": "Enter the PIN"})
        if path == "/api/action":
            action = str(body.get("action", ""))
            if not re.match(r"^[a-z_]{1,24}$", action):
                return self._send(400, {"error": "bad action"})
            ok, msg = self.remote.ask(action, body)
            return self._send(200 if ok else 409, {"ok": ok, "message": msg})
        return self._send(404, {"error": "not found"})
