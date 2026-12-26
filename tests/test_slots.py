import sys, time, os
sys.path.insert(0, sys.argv[1]); import arcadekiosk as K
T = sys.argv[2]
SHOTS = os.environ.get("SHOTS")
K.KIOSK_FLAG = T + "/kiosk_active"; K.FEATURES_PATH = T + "/MiSTer_features"; K.KIOSK_BOOT_FLAG = T + "/kiosk_boot"
K.CONFIG_PATH = T + "/kiosk/kiosk.ini"; K.STATE_PATH = T + "/state.json"; K.CACHE_PATH = T + "/cache.json"
K.LOG_PATH = T + "/log.txt"; K.STATUS_PATH = T + "/status.json"; K.CTL_PATH = T + "/ctl"; K.VOLUME_PATH = T + "/vol"
for k, v in (("arcade_dir", T + "/_Arcade"), ("menu_button", "BTN_BASE4"), ("operator_button", "BTN_BASE5"),
             ("exit_grace_s", "0"), ("operator_hold_ms", "0"), ("inputs_dir", T + "/inputs"), ("save_nvram", "off")):
    K.set_config_value(k, v)
fails = 0
def check(c, m):
    global fails; print(("PASS " if c else "FAIL ") + m); fails += 0 if c else 1
cmds = []; core = {"name": "MENU", "stamp": 1}
K.mister_cmd = lambda t, quiet=False: cmds.append(t) or True
K.core_name = lambda: core["name"]; K.core_stamp = lambda: core["stamp"]; K.mister_ready = lambda: True
K.set_tty_mode = lambda m: None
def newcore(n): core["name"] = n; core["stamp"] += 1
def fake_activate(self):
    self.fb = type("F", (), {"present": lambda s, c: None, "clear": lambda s: None, "close": lambda s: None,
                             "xres": 320, "yres": 240, "fmt": K.PixelFormat()})()
    self.make_canvases(); return True
K.Kiosk.activate_framebuffer = fake_activate
K.Kiosk.release_framebuffer = lambda self, text_mode=True, clear=True: setattr(self, "fb", None)
K.Kiosk.scan_devices = lambda self: None
class FakeVirt:
    def emit(s, t, c, v, sync=False): pass
    def close(s): pass
class FakeDev(K.PhysicalDevice):
    def __init__(s):
        s.path, s.name, s.vendor, s.product, s.phys = "/dev/input/event1", "Encoder", 1, 2, "usb"
        s.fd = -1; s.grabbed = True; s.virtual = FakeVirt(); s.pressed = set(); s.abs_state = {}
        s.absinfo = {K.ABS_X: (127, 0, 255, 0, 0, 0), K.ABS_Y: (127, 0, 255, 0, 0, 0)}; s.keys = []
k = K.Kiosk(); d = FakeDev(); k.devices = {d.path: d}
def press(c): k.handle_events(d, [(1, c, 1)]); k.handle_events(d, [(1, c, 0)])
def poll(n=3):
    for _ in range(n):
        k.poll_core(time.monotonic())
MENU = K.parse_code("BTN_BASE4")
def shot(name):
    if SHOTS:
        k.need_redraw = True; k.draw()
        (getattr(k, "lcanvas", None) or k.canvas).save_ppm(os.path.join(SHOTS, name + ".ppm"))
def later(s):                                   # let time pass on the slot screen
    k.last_activity = time.monotonic() - s; k.slot_tick(time.monotonic())

poll(); check(k.mode == "launcher" and not isinstance(k.view, K.SlotView), "slots off: the game list as usual")

# ---- choosing the games in the operator menu
k.set_locked(False)
items = [it[0] for it in k.opview.items()]
check("GAME SLOTS" in items and k.opview.slots_text() == "OFF", "GAME SLOTS in the operator menu, OFF")
k.opview.sel = items.index("GAME SLOTS")
k.opview.move("x", 1); k.opview.move("x", 1)
check(K.load_config()["game_slots"] == "4" and k.opview.slots_text() == "4: 0 SET", "left/right: 2, then 4 slots")
press(0x120)
check(k.opview.page == "slots" and len([1 for _, r in k.opview.lines if isinstance(r, int)]) == 4,
      "page shows 4 slots, then the games")
paths = [g["path"] for g in sorted(k.all_games(), key=lambda g: g["label"].lower())][:5]
def pick(path):
    k.opview.sel = [i for i, (_, r) in enumerate(k.opview.lines) if r == path][0]; press(0x120)
for p in paths[:4]:
    pick(p)
check([K.load_config()["slot_%d" % i] for i in (1, 2, 3, 4)] == paths[:4], "button 1 fills the slots in order")
k.opview.toast = None; shot("slots_page")
pick(paths[4]); check("FULL" in k.opview.toast and k.opview.slot_paths() == paths[:4], "a fifth game: slots are full")
pick(paths[1]); check(k.opview.slot_paths()[1] == "", "a chosen game again: taken out")
pick(paths[1]); check(k.opview.slot_paths() == paths[:4], "put back in the free slot")
k.opview.sel = 2; press(0x120); check(k.opview.slot_paths()[2] == "", "button 1 on a slot empties it")
pick(paths[2]); press(0x121); check(k.opview.slots_text() == "4", "back on the menu: 4")

# ---- playing
cmds.clear(); k.set_locked(True)
check(k.mode == "launcher" and isinstance(k.view, K.SlotView) and k.view.sel == 0 and not cmds, "locked: slot screen, slot 1")
k.slot_tick(time.monotonic()); check(k.view.starts_in == 4, "counts down from 4"); k.view.toast = None; shot("slots")
later(4.1); check(k.mode == "game" and cmds[-1] == "load_core " + paths[0], "slot 1 starts by itself")
plays = lambda p: k.state.get("plays", {}).get(p, 0)
check(plays(paths[0]) == 0, "not counted as a play yet")
newcore("a"); poll(); press(0x120); press(0x120); check(plays(paths[0]) == 1, "counted once somebody plays")
def menu_on():
    press(MENU); assert k.mode == K.S_RETURNING; newcore("MENU"); poll()
menu_on(); check(k.mode == "launcher" and k.view.sel == 1, "MENU in a game: slot 2 highlighted")
press(MENU); check(k.view.sel == 2 and k.mode == "launcher", "MENU again: on to slot 3")
later(1); check(k.mode == "launcher", "still counting down after 1 s")
press(0x120); check(k.mode == "game" and cmds[-1] == "load_core " + paths[2], "button 1 starts it at once")
newcore("c"); poll(); menu_on(); check(k.view.sel == 3, "then slot 4")
later(5); newcore("d"); poll(); menu_on(); check(k.view.sel == 0, "after the last slot, slot 1 again")
press(0x122); check(k.view.sel == 3, "button 3: previous")
press(0x121); check(k.view.sel == 0, "button 2: next")
k.op_down_at = time.monotonic(); later(9)
check(k.mode == "launcher", "doesn't start while OPERATOR is held"); k.op_down_at = None
press(0x121); later(5); newcore("b"); poll()
newcore("MENU"); poll(); check(k.view.sel == 1, "a game that drops out: the same slot again")

# ---- coins
k.bank_coin(d, 0x128); check(len(k.state["coins"]) == 1, "coin on the slot screen is held")
later(5); check(len(k.coin_queue) == 1, "and goes to the game")
newcore("b"); poll(); menu_on(); check(len(k.state["coins"]) == 1, "switching before it went in keeps it")
k.state["coins"] = []

# ---- games that won't start: move on, then the list
k.cfg["launch_timeout_s"] = "0"; seen = []
for i in range(4):
    later(5); seen.append(cmds[-1]); k.game_started = time.monotonic() - 10; k.game_seen_core = False
    k.poll_core(time.monotonic()); k.poll_core(time.monotonic())
check(len(set(seen)) == 4 and not isinstance(k.view, K.SlotView) and k.mode == "launcher",
      "all four won't start: tried each, then the list")
k.cfg["launch_timeout_s"] = "12"

# ---- power cut
k.state["slot"] = paths[2]; K.save_state(k.state); newcore("MENU")
k = K.Kiosk(); k.devices = {d.path: d}; poll()
check(isinstance(k.view, K.SlotView) and k.view.sel == 2, "after a reboot: the last slot")
k.cfg["slot_start_s"] = "0"; later(999); check(k.mode == "launcher" and k.view.starts_in is None, "slot_start_s = 0 waits")
check([g["path"] for g in k.attract_pool()] == paths[:4], "demos only from the slots")
k.rescan_games(); check(isinstance(k.view, K.SlotView) and k.view.sel == 2, "a rescan keeps the slot screen")
k.cfg["slot_start_s"] = "4"
ok, msg = k.remote_action("quit", {}); check(not ok, "phone: nothing to quit on the slot screen")
later(5); newcore("c"); poll(); ok, msg = k.remote_action("quit", {}); newcore("MENU"); poll()
check(ok and k.view.sel == 3, "phone's Next game goes to the next slot")

# ---- SLOT SWITCH: DIRECT
k.set_locked(False); poll()
i = [it[0] for it in k.opview.items()].index("SLOT SWITCH")
check(k.opview.items()[i][1]() == "SCREEN", "SLOT SWITCH starts as SCREEN")
k.opview.sel = i; k.opview.move("x", 1)
check(K.load_config()["slot_switch"] == "direct" and k.opview.items()[i][1]() == "DIRECT", "changed to DIRECT")
k.state["slot"] = paths[0]; k.set_locked(True); poll()
later(1.1); check(k.mode == "game" and cmds[-1] == "load_core " + paths[0], "direct: first game starts after 1 s")
press(MENU); check(k.slot_pending and cmds[-1] == "load_core " + paths[0], "MENU while it loads: remembered")
newcore("a"); cmds.clear(); poll(1)
check(cmds == ["load_core " + paths[1]] and k.mode == "game", "and done once it's up, straight to slot 2")
poll(); check(not k.game_seen_core, "the old game's core isn't taken for the new one")
newcore("a"); poll(); check(k.game_seen_core, "new core up (even with the same name)")
k.bank_coin(d, 0x128); k.coin_queue = [tuple(c) for c in k.state["coins"]]; k.state["coins"] = []
cmds.clear(); press(MENU)
check(cmds == ["load_core " + paths[2]] and "menu.rbf" not in " ".join(cmds), "MENU: straight to slot 3, no menu core")
check(len(k.coin_queue) == 1, "a credit the last game never got goes along"); k.coin_queue = []
check("slot switch took" in open(K.LOG_PATH).read(), "load time logged")
cmds.clear(); k.game_started -= 6; poll()
check(cmds == ["load_core " + paths[2]], "request lost: asked again, once")
k.game_started -= 60; k.cfg["launch_timeout_s"] = "12"; poll(1)
check(k.mode == K.S_RETURNING and "menu.rbf" in cmds[-1], "still nothing: back by the slot screen")
newcore("MENU"); poll(); check(k.view.sel == 3, "on the slot after the one that failed")
later(1.5); check(k.mode == "launcher", "after a failure the full countdown runs")
later(5); newcore("d"); poll(); cmds.clear(); k.next_slot("no input for 60 s")
check(cmds == ["load_core " + paths[0]], "idle: straight on, last slot back to the first")
newcore("a"); poll(); ok, msg = k.remote_action("quit", {}); check(ok and cmds[-1] == "load_core " + paths[1], "phone's Next game too")
newcore("b"); poll(); k.set_locked(False); newcore("MENU"); poll(); check(k.mode == "operator", "OPERATOR still gets out")
k.cfg["slot_switch"] = "screen"; k.set_locked(True); poll()

# ---- keeping the files in memory
P = K.preload
M = T + "/media"; P.MEDIA, P.FAT = M, M + "/fat"
def put(path, n=10):
    os.makedirs(os.path.dirname(path), exist_ok=True); open(path, "wb").write(b"x" * n); return path
def text(path, t):
    os.makedirs(os.path.dirname(path), exist_ok=True); open(path, "w").write(t); return path
A = M + "/fat/_Arcade"
old = put(A + "/cores/Galaga_20230101.rbf"); new = put(A + "/cores/Arcade-Galaga_20220101.rbf"); new = put(A + "/cores/Galaga_20240101.rbf", 20)
put(A + "/cores/GalagaX_20990101.rbf")
z1 = put(M + "/fat/games/mame/galaga.zip", 30); z2 = put(M + "/usb0/games/mame/namco51.zip", 40); hb = put(M + "/fat/games/hbmame/hb.zip")
mra = text(A + "/_Shooters/Galaga.mra", '''<misterromdescription><rbf>galaga</rbf><!-- <rom zip="no.zip"/> -->
<rom index="0" zip="galaga.zip|gallag.zip"><part name="a"/><part zip="namco51.zip" name="b"/></rom><rom index="3" zip="/hbmame/hb.zip"/></misterromdescription>''')
check(P.game_files(mra) == [new, z1, z2, hb], ".mra: newest core, and its zips wherever they are")
neo = put(A + "/cores/NeoGeo_20240101.rbf"); rom = put(M + "/fat/games/NeoGeo/mslug.neo"); inzip = put(M + "/fat/games/NeoGeo/all.zip")
def mgl(p): return text(A + "/t.mgl", '<mistergamedescription><rbf>_Arcade/cores/NeoGeo</rbf><file delay="1" type="f" index="1" path="%s"/></mistergamedescription>' % p)
check(P.game_files(mgl("mslug.neo")) == [neo, rom], ".mgl: core and ROM")
check(P.game_files(mgl("../../../../games/NeoGeo/mslug.neo")) == [neo, rom], ".mgl with a ../ path")
check(P.game_files(mgl("all.zip/mslug.neo")) == [neo, inzip], ".mgl with a ROM in a zip")
check(P.game_files(mgl("gone.neo")) == [neo] and P.game_files("/nowhere.mra") == [], "missing files are left out")
two = [mra, mgl("mslug.neo")]
check(P.warm(two, memory=P.RESERVE + 1000) == (2, 20 + 30 + 40 + 10 + 20, 0), "both games read")
check(P.warm(two, memory=P.RESERVE + 50)[::2] == (1, 1), "a game that doesn't fit is left out, smaller ones still go in")
waits = iter([True, True, False]); slept = []
P.time.sleep = lambda s: slept.append(s) or None
P.warm([mra], busy=lambda: next(waits, False), memory=P.RESERVE + 1000); check(len(slept) == 2, "waits while a game is loading")
k.preload_thread and k.preload_thread.join(5); check("games in memory" in open(K.LOG_PATH).read(), "the kiosk preloads by itself")
k.preload_thread = None; k.cfg["slot_preload"] = "0"; k.preload_slots(); check(k.preload_thread is None, "slot_preload = 0 turns it off")

# ---- layouts
games = k.view.all_games
more = paths + [g["path"] for g in games if g["path"] not in paths]
for n in (6, 4, 2):
    k.cfg["game_slots"] = str(n)
    for i, p in enumerate(more[:6], 1):
        k.cfg["slot_%d" % i] = p
    for scr in ("yoko", "tate_cw"):
        k.cfg["screen"] = scr; k.make_canvases()
        k.view = k.make_view(games); k.view.starts_in = 3; k.draw(); shot("slots_%d_%s" % (n, scr))
check(len(k.view.games) == 2, "2, 4 and 6 slots draw, YOKO and TATE")
k.cfg["slot_1"] = "/nowhere.mra"; check(len(k.slot_games(games)) == 1, "a missing game is left out")
k.cfg["slot_2"] = ""; check(not isinstance(k.make_view(games), K.SlotView), "empty slots: the game list")
k.cfg["slot_2"] = paths[1]; k.cfg["single_game"] = paths[0]
check(k.slot_games(games) == [], "single game wins if both are set in kiosk.ini")
print("%d failure(s)" % fails)
