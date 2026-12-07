import sys, time, os, json, socket, threading
import urllib.request, urllib.error
sys.path.insert(0, sys.argv[1]); import arcadekiosk as K
import remote as R
T = sys.argv[2]
SHOTS = os.environ.get("SHOTS")
K.KIOSK_FLAG = T + "/kiosk_active"; K.FEATURES_PATH = T + "/MiSTer_features"; K.KIOSK_BOOT_FLAG = T + "/kiosk_boot"
K.CONFIG_PATH = T + "/kiosk/kiosk.ini"; K.STATE_PATH = T + "/state.json"; K.CACHE_PATH = T + "/cache.json"
K.LOG_PATH = T + "/log.txt"; K.STATUS_PATH = T + "/status.json"; K.CTL_PATH = T + "/ctl"; K.VOLUME_PATH = T + "/vol"
s = socket.socket(); s.bind(("127.0.0.1", 0)); PORT = s.getsockname()[1]; s.close()
os.makedirs(T + "/art")
for k, v in (("arcade_dir", T + "/_Arcade"), ("menu_button", "BTN_BASE4"), ("operator_button", "BTN_BASE5"),
             ("exit_grace_s", "0"), ("operator_hold_ms", "1500"), ("remote_port", str(PORT)),
             ("art_dir", T + "/art"), ("save_nvram", "off"), ("attract_idle_s", "0")):
    K.set_config_value(k, v)
fails = 0
def check(c, m):
    global fails; print(("PASS " if c else "FAIL ") + m); fails += 0 if c else 1

cmds = []; core = {"name": "MENU", "stamp": 1}
K.mister_cmd = lambda t, quiet=False: cmds.append(t) or True
K.core_name = lambda: core["name"]; K.core_stamp = lambda: core["stamp"]; K.mister_ready = lambda: True
K.set_tty_mode = lambda m: None
def fake_activate(self):
    self.fb = type("F", (), {"present": lambda s, c: None, "clear": lambda s: None,
                             "close": lambda s: None, "xres": 320, "yres": 240, "fmt": K.PixelFormat()})()
    self.make_canvases(); return True
K.Kiosk.activate_framebuffer = fake_activate
K.Kiosk.release_framebuffer = lambda self, text_mode=True, clear=True: setattr(self, "fb", None)
K.Kiosk.scan_devices = lambda self: None
rebooted = []
K.os.system = lambda c: rebooted.append(c) or 0
R.local_ip = lambda: "127.0.0.1"
class FakeVirt:
    def emit(s, t, c, v, sync=False): pass
    def close(s): pass
class FakeDev(K.PhysicalDevice):
    def __init__(s):
        s.path, s.name, s.vendor, s.product, s.phys = "/dev/input/event1", "Encoder", 1, 2, "usb"
        s.fd = -1; s.grabbed = True; s.virtual = FakeVirt(); s.pressed = set(); s.abs_state = {}
        s.absinfo = {K.ABS_X: (127, 0, 255, 0, 0, 0), K.ABS_Y: (127, 0, 255, 0, 0, 0)}; s.keys = [0x120, 0x128]
k = K.Kiosk(); d = FakeDev(); k.devices = {d.path: d}
def newcore(n): core["name"] = n; core["stamp"] += 1
lock = threading.Lock()
def poll(n=3):
    for _ in range(n):
        with lock:
            k.poll_core(time.monotonic())

# The kiosk's main loop, in a thread for the test: carries out what the phone asks
stop = False
def mainloop():
    while not stop:
        with lock:
            if k.remote:
                k.remote_tick(time.monotonic())
        time.sleep(0.02)
threading.Thread(target=mainloop, daemon=True).start()

BASE = "http://127.0.0.1:%d" % PORT
cookie = {"v": ""}
def req(path, body=None, headers=None, raw=False):
    h = dict(headers or {})
    if cookie["v"]:
        h["Cookie"] = "mo_session=" + cookie["v"]
    data = None
    if body is not None:
        data = json.dumps(body).encode(); h["Content-Type"] = "application/json"
    r = urllib.request.Request(BASE + path, data=data, headers=h, method="POST" if body is not None else "GET")
    try:
        with urllib.request.urlopen(r, timeout=10) as resp:
            out = resp.read()
            sc = resp.headers.get("Set-Cookie", "")
            if "mo_session=" in sc:
                cookie["v"] = sc.split("mo_session=", 1)[1].split(";", 1)[0]
            return resp.status, (out if raw else json.loads(out or b"{}")), resp.headers
    except urllib.error.HTTPError as e:
        out = e.read()
        try:
            return e.code, (out if raw else json.loads(out or b"{}")), e.headers
        except ValueError:
            return e.code, out, e.headers
def wait_snap(cond, t=3):
    end = time.time() + t
    while time.time() < end:
        st = req("/api/status")[1]
        if cond(st):
            return st
        time.sleep(0.1)
    return req("/api/status")[1]

poll()
check(k.mode == "launcher" and k.remote is None, "remote is off by default")
try:
    urllib.request.urlopen(BASE + "/", timeout=2); check(False, "nothing listening")
except Exception:
    check(True, "nothing listening while it's off")

# ---- turn it on in the operator menu
k.set_locked(False)
labels = [it[0] for it in k.opview.items()]
check("REMOTE CONTROL" in labels and k.opview.remote_text() == "OFF", "REMOTE CONTROL item, OFF")
with lock:
    k.opview.toggle_remote(1)
check(k.remote is not None and K.load_config()["remote"] == "1", "turned on, saved")
pin = k.remote.pin
check(len(pin) == 6 and pin.isdigit() and k.state["remote_pin"] == pin, "a 6-digit PIN is made up and kept")
k.opview.open_page("remote")
if SHOTS:
    k.need_redraw = True; k.draw(); k.canvas.save_ppm(os.path.join(SHOTS, "remote_page.ppm"))
k.need_redraw = True; k.draw()
try:
    import numpy as np, zxingcpp
    c = k.canvas
    a = np.frombuffer(bytes(c.buf), np.uint8).reshape(c.h, c.stride // c.Bpp, c.Bpp)[:, :c.w, :3]
    res = zxingcpp.read_barcodes(np.ascontiguousarray(a))
    check(res and res[0].text == "http://127.0.0.1:%d/?pin=%s" % (PORT, pin),
          "QR code on the screen scans: %s" % (res[0].text if res else None))
except ImportError:
    print("SKIP QR scan (no zxingcpp)")
k.opview.back()
with lock:
    k.set_locked(True)
poll()

# ---- the page and signing in
st, body, h = req("/", raw=True)
check(st == 200 and b"MisterOperator Remote" in body and "text/html" in h["Content-Type"], "page served")
check(req("/mascot.svg", raw=True)[0] == 200 and req("/manifest.json", raw=True)[0] == 200, "mascot and manifest served")
check(req("/api/status")[0] == 401, "status needs the PIN")
check(req("/api/action", {"action": "quit"})[0] == 401, "actions need the PIN")
check(req("/api/login", {"pin": "000000" if pin != "000000" else "111111"})[0] == 403, "wrong PIN refused")
st, body, h = req("/api/login", {"pin": pin}, headers={"Origin": "http://evil.example"})
check(st == 403 and not cookie["v"], "sign-in from another site refused")
st, body, h = req("/api/login", {"pin": pin})
check(st == 200 and cookie["v"] and "HttpOnly" in h["Set-Cookie"] and "SameSite=Strict" in h["Set-Cookie"],
      "right PIN: session cookie (HttpOnly, SameSite=Strict)")
check(req("/api/session")[1]["signed_in"] is True, "session recognised")
time.sleep(0.2)
check(len(K.load_state().get("remote_tokens", {})) == 1 and cookie["v"] not in json.dumps(K.load_state()),
      "session kept across restarts, stored hashed")

st = wait_snap(lambda s: s.get("mode") == "launcher")
check(st["mode"] == "launcher" and st["locked"] and st["version"] == K.VERSION and st["game"] is None,
      "status: game list, locked, version")

# ---- games and art
galaga = [f for f in os.listdir(T + "/_Arcade") if f.startswith("Galaga")][0][:-4]
open(T + "/art/" + galaga + ".rgb", "wb").write(bytes([40, 150, 85]) * (100 * 75))
with lock:
    k.rescan_games()
time.sleep(0.6)
st, body, h = req("/api/games")
games = body["games"]
g = [x for x in games if x["label"].startswith("Galaga")][0]
check(st == 200 and len(games) == len(k.view.all_games) and g["art"] and g["year"], "game list with details (%d games)" % len(games))
check(req("/api/games", headers={"If-None-Match": h["ETag"]})[0] == 304, "unchanged list: 304")
st, png, h = req("/api/art?id=%d" % g["id"], raw=True)
check(st == 200 and png[:8] == b"\x89PNG\r\n\x1a\n" and h["Content-Type"] == "image/png", "box art as PNG")
check(req("/api/art?id=99999", raw=True)[0] == 404, "no art: 404")

# ---- start a game from the list
cmds.clear()
st, body, _ = req("/api/action", {"action": "launch", "id": g["id"]})
check(st == 200 and body["ok"] and "Galaga" in body["message"] and k.mode == "game"
      and cmds[-1] == "load_core " + k.remote_games[g["id"]]["path"], "launch from the phone: %s" % body.get("message"))
newcore("galaga"); poll()
st = wait_snap(lambda s: s.get("game"))
check(st["mode"] == "game" and st["game"] and st["game"]["label"].startswith("Galaga") and st["game"]["art"],
      "status shows the game playing")

# another game while one is playing: quit, then start it
bj = [x for x in games if x["label"].startswith("Bomb Jack")][0]
cmds.clear()
st, body, _ = req("/api/action", {"action": "launch", "id": bj["id"]})
check(body["ok"] and k.pending_launch == k.remote_games[bj["id"]]["path"], "second game queued while one plays")
newcore("MENU"); poll(5)
check(k.mode == "game" and cmds[-1] == "load_core " + k.remote_games[bj["id"]]["path"],
      "...the first game quits and the new one starts")
newcore("bombjack"); poll()

# quit
st, body, _ = req("/api/action", {"action": "quit"})
check(body["ok"] and k.mode == "returning", "quit from the phone")
newcore("MENU"); poll()
check(k.mode == "launcher", "back on the game list")
check(req("/api/action", {"action": "quit"})[1]["ok"] is False, "quit with no game: says so")

# credits and volume
st, body, _ = req("/api/action", {"action": "credit", "delta": 1})
st, body, _ = req("/api/action", {"action": "credit", "delta": 1})
check(body["ok"] and len(k.state["coins"]) == 2 and body["message"] == "Credits: 2", "credits added")
req("/api/action", {"action": "credit", "delta": -1})
check(len(k.state["coins"]) == 1, "credit removed")
k.volume = (4, False); cmds.clear()
req("/api/action", {"action": "volume", "delta": 1})
check(k.volume == (5, False) and cmds[-1] == "volume 5", "volume up")
req("/api/action", {"action": "mute"})
check(k.volume[1] and cmds[-1] == "volume mute", "mute")
req("/api/action", {"action": "mute"})
check(not k.volume[1] and cmds[-1] == "volume unmute", "unmute")
st = wait_snap(lambda s: s["credits"] == 1 and s["volume"]["level"] == 5)
check(st["credits"] == 1 and st["volume"] == {"level": 5, "muted": False}, "status shows credits and volume")

# attract, rescan
st, body, _ = req("/api/action", {"action": "attract"})
check(body["ok"] and k.mode == "attract", "start the demo")
newcore("demo"); poll()
st = wait_snap(lambda s: s["mode"] == "attract" and s["game"])
check(st["game"] is not None, "status shows the demo game")
st, body, _ = req("/api/action", {"action": "quit"})
check(body["ok"] and "Demo" in body["message"], "stop the demo")
newcore("MENU"); poll()
check(req("/api/action", {"action": "rescan"})[1]["message"].endswith("games"), "rescan")

# unlock / lock
st, body, _ = req("/api/action", {"action": "unlock"})
check(body["ok"] and not k.state["locked"] and k.mode == "operator", "unlock: operator menu on the cabinet")
check(req("/api/action", {"action": "launch", "id": g["id"]})[1]["ok"] is False, "no launching while unlocked")
st, body, _ = req("/api/action", {"action": "lock"})
check(body["ok"] and k.state["locked"] and k.mode == "launcher", "lock again")

# reboot needs confirming
check(req("/api/action", {"action": "reboot"})[1]["ok"] is False and not rebooted, "reboot needs confirm")
req("/api/action", {"action": "reboot", "confirm": True})
check(rebooted and "reboot" in rebooted[-1], "reboot")

check(req("/api/action", {"action": "rm -rf"})[0] == 400, "odd action names refused")
check(req("/api/action", {"action": "nope"})[1]["ok"] is False, "unknown action")

# too many wrong PINs
good = cookie["v"]; cookie["v"] = ""
k.remote.failures.clear()
codes = [req("/api/login", {"pin": "1" * 7})[0] for _ in range(6)]
check(codes[:5] == [403] * 5 and codes[5] == 429, "5 wrong PINs: locked out (%s)" % codes)
check(req("/api/login", {"pin": pin})[0] == 429, "...even with the right PIN, for a minute")
k.remote.failures.clear()

# new PIN signs everyone out
cookie["v"] = good
k.set_locked(False); k.opview.open_page("remote")
import types
def press(c):
    k.handle_events(d, [(1, c, 1)]); k.handle_events(d, [(1, c, 0)])
with lock:
    press(0x120)
check(k.remote.pin == pin, "one press of 1 only asks")
with lock:
    press(0x120)
check(k.remote.pin != pin and req("/api/status")[0] == 401, "second press: new PIN, phones signed out")
pin2 = k.remote.pin
check(req("/api/login", {"pin": pin2})[0] == 200, "new PIN works")

# turn it off
with lock:
    k.opview.back(); k.opview.toggle_remote(-1)
check(k.remote is None and K.load_config()["remote"] == "0", "turned off")
try:
    urllib.request.urlopen(BASE + "/api/session", timeout=2); check(False, "server stopped")
except Exception:
    check(True, "server stopped")

# kiosk.ini PIN
K.set_config_value("remote_pin", "4321"); k.cfg["remote_pin"] = "4321"
with lock:
    k.start_remote()
check(k.remote.pin == "4321", "remote_pin in kiosk.ini is used")
k.stop_remote()
stop = True
print("%d failure(s)" % fails)
