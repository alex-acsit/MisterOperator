import sys, os
sys.path.insert(0, sys.argv[1]); import arcadekiosk as K
T = sys.argv[2]
K.KIOSK_FLAG = T + "/kiosk_active"; K.FEATURES_PATH = T + "/MiSTer_features"; K.KIOSK_BOOT_FLAG = T + "/kiosk_boot"
K.CONFIG_PATH = T + "/kiosk/kiosk.ini"; K.STATE_PATH = T + "/state.json"; K.CACHE_PATH = T + "/cache.json"
K.LOG_PATH = T + "/log.txt"; K.STATUS_PATH = T + "/status.json"; K.CTL_PATH = T + "/ctl"; K.VOLUME_PATH = T + "/vol"
fails = 0
def check(c, m):
    global fails; print(("PASS " if c else "FAIL ") + m); fails += 0 if c else 1

# Defender (Red Label).mra, MiSTer-devel/Arcade-Defender_MiSTer
NAMES = "Fire,Thrust,Smart Bomb,Hyperspace,Reverse,Start 1P,Start 2P,Coin,Advance,Auto Up,High Score Reset,Pause"
cfg = dict(K.DEFAULTS)
plan = {n: role for _, n, role in K.plan_layout(cfg, NAMES)}
check([plan[n] for n in ("Fire", "Thrust", "Smart Bomb", "Hyperspace", "Reverse")] ==
      [("panel", i) for i in (1, 2, 3, 4, 5)], "Defender: its 5 buttons on panel 1-5 (%s)" % K.describe_plan(K.plan_layout(cfg, NAMES)))
check(all(plan[n][0] == "off" for n in ("Advance", "Auto Up", "High Score Reset", "Pause")),
      "Advance, Auto Up, High Score Reset and Pause stay off the panel")
check(not any(r == ("panel", 6) for r in plan.values()), "nothing on panel button 6")
old = dict(cfg, drop_buttons=K.OLD_DROP_BUTTONS)
check(dict((n, r) for _, n, r in K.plan_layout(old, NAMES))["Advance"] == ("panel", 6),
      "(the old list put Advance on button 6)")
# Robotron uses "Auto-Up" with a hyphen in some MRAs
check(dict((n, r) for _, n, r in K.plan_layout(cfg, "Fire Up,Fire Down,Fire Left,Fire Right,Start 1P,Coin,Auto-Up,Advance"))["Auto-Up"][0] == "off",
      "Auto-Up (hyphen) dropped too")

# old default in kiosk.ini: moved to the new list once; a list of one's own is kept
K.set_config_value("drop_buttons", K.OLD_DROP_BUTTONS)
k = K.Kiosk()
check(K.load_config()["drop_buttons"] == K.DEFAULTS["drop_buttons"] and k.cfg["drop_buttons"] == K.DEFAULTS["drop_buttons"],
      "old default list updated")
K.set_config_value("drop_buttons", "pause,service")
K.Kiosk()
check(K.load_config()["drop_buttons"] == "pause,service", "only once: a later choice stays")
st = K.load_state(); st.pop("drop_operator_buttons"); K.save_state(st)
K.Kiosk()
check(K.load_config()["drop_buttons"] == "pause,service", "an edited list is never replaced")
print("%d failure(s)" % fails)
