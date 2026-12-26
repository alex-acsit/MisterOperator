"""Preparing an SD card for a MiSTer.

Layout (the same as MiSTer's own installers make):
  partition 1   exFAT "MiSTer_Data", nearly the whole card
  partition 2   type A2, 4 MiB at the end, holding linux/uboot.img

Only removable drives (USB readers, SD slots) are ever offered or written to, and
the part that writes checks that again for itself before it touches anything.
"""
import json
import os
import re
import struct
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
WINDOWS = sys.platform == "win32"
SEC = 512
MIB = 1024 * 1024
LABEL = "MiSTer_Data"
P1_START = 8192                 # 4 MiB, a multiple of common erase-block sizes
BOOT_SECTORS = 8192             # 4 MiB for the bootloader
MIN_BYTES, MAX_BYTES = 1800 * 1000 * 1000, 2 * 1024 ** 4 - 1


class CardError(Exception):
    pass


# ---------------------------------------------------------------------------
# exFAT
# ---------------------------------------------------------------------------
def _rol_sum(data, value, skip=()):
    for i, b in enumerate(data):
        if i not in skip:
            value = (((value << 31) | (value >> 1)) + b) & 0xFFFFFFFF
    return value


def exfat_layout(sectors):
    size = sectors * SEC
    shift = 3 if size <= 256 * MIB else 6 if size <= 32 * 1024 * MIB else 8     # 4K, 32K, 128K clusters
    spc = 1 << shift
    fat_off = 2048
    n = (sectors - fat_off) // spc
    fat_len = -(-(n + 2) * 4 // SEC)
    heap = -(-(fat_off + fat_len) // 2048) * 2048
    count = (sectors - heap) // spc
    return {"shift": shift, "spc": spc, "fat_off": fat_off, "fat_len": fat_len, "heap": heap, "count": count}


def write_exfat(f, start, sectors, label=LABEL, progress=lambda p: None):
    """An empty exFAT file system at sector `start` of the open disk/file f."""
    L = exfat_layout(sectors)
    csize = L["spc"] * SEC
    with open(os.path.join(HERE, "upcase.bin"), "rb") as u:
        upcase = u.read()
    bitmap_len = -(-L["count"] // 8)
    clus = lambda n: -(-n // csize)
    bm_c, up_c = clus(bitmap_len), clus(len(upcase))
    bm, up = 2, 2 + bm_c
    root = up + up_c
    used = bm_c + up_c + 1

    # FAT: the three chains, everything else free
    fat = bytearray(L["fat_len"] * SEC)
    struct.pack_into("<II", fat, 0, 0xFFFFFFF8, 0xFFFFFFFF)
    for first, n in ((bm, bm_c), (up, up_c), (root, 1)):
        for i in range(n):
            struct.pack_into("<I", fat, (first + i) * 4, first + i + 1 if i < n - 1 else 0xFFFFFFFF)
    # allocation bitmap
    bitmap = bytearray(bm_c * csize)
    for i in range(used):
        bitmap[i >> 3] |= 1 << (i & 7)
    # root directory
    rootdir = bytearray(csize)
    name = label.encode("utf-16-le")[:22]
    rootdir[0:2 + len(name)] = bytes([0x83, len(name) // 2]) + name
    struct.pack_into("<BB18xIQ", rootdir, 32, 0x81, 0, bm, bitmap_len)
    struct.pack_into("<B3xI12xIQ", rootdir, 64, 0x82, _rol_sum(upcase, 0), up, len(upcase))

    # boot region
    boot = bytearray(11 * SEC)
    boot[0:11] = b"\xEB\x76\x90EXFAT   "
    struct.pack_into("<QQIIIIIIHHBBBBB", boot, 64, start, sectors, L["fat_off"], L["fat_len"], L["heap"], L["count"],
                     root, struct.unpack("<I", os.urandom(4))[0], 0x0100, 0, 9, L["shift"], 1, 0x80,
                     used * 100 // L["count"])
    boot[120:510] = b"\xF4" * 390
    for s in range(0, 9):
        boot[s * SEC + 510:s * SEC + 512] = b"\x55\xAA"
    ck = struct.pack("<I", _rol_sum(boot, 0, (106, 107, 112))) * (SEC // 4)

    def put(sector, data):
        f.seek((start + sector) * SEC)
        data = bytes(data)
        for i in range(0, len(data), MIB):
            f.write(data[i:i + MIB])

    put(24, bytes((L["fat_off"] - 24) * SEC))
    put(L["fat_off"], fat)
    progress(0.5)
    put(L["heap"], bitmap)
    put(L["heap"] + (up - 2) * L["spc"], upcase + bytes(up_c * csize - len(upcase)))
    put(L["heap"] + (root - 2) * L["spc"], rootdir)
    put(12, boot + ck)                                  # backup first, then the real one
    put(0, boot + ck)
    progress(1.0)


# ---------------------------------------------------------------------------
# The whole card
# ---------------------------------------------------------------------------
def card_layout(total_sectors):
    boot = (total_sectors - BOOT_SECTORS) // 2048 * 2048
    return {"data": (P1_START, boot - P1_START), "boot": (boot, BOOT_SECTORS)}


def make_mbr(total_sectors):
    lay = card_layout(total_sectors)
    mbr = bytearray(SEC)
    mbr[440:444] = os.urandom(4)
    for i, (kind, (start, n)) in enumerate(((0x07, lay["data"]), (0xA2, lay["boot"]))):
        struct.pack_into("<B3sB3sII", mbr, 446 + 16 * i, 0, b"\xFE\xFF\xFF", kind, b"\xFE\xFF\xFF", start, n)
    mbr[510:512] = b"\x55\xAA"
    return bytes(mbr)


def write_card(f, total_bytes, uboot, progress=lambda p, msg: None):
    """Partition and format an open disk (or image file) and put the bootloader on it."""
    total = total_bytes // SEC
    if not MIN_BYTES <= total_bytes <= MAX_BYTES:
        raise CardError("That card is too small or too big (2 GB to 2 TB).")
    if not 100_000 < len(uboot) <= BOOT_SECTORS * SEC:
        raise CardError("The MiSTer bootloader file looks wrong.")
    lay = card_layout(total)
    progress(0.02, "Clearing the old partitions")
    for off in (0, (total - 2048) * SEC):               # start of the card, and the end (GPT backup)
        for i in range(4 if off == 0 else 1):
            f.seek(off + i * MIB)
            f.write(bytes(MIB))
    progress(0.1, "Formatting (exFAT)")
    write_exfat(f, *lay["data"], progress=lambda p: progress(0.1 + 0.6 * p, "Formatting (exFAT)"))
    progress(0.75, "Writing the MiSTer bootloader")
    f.seek(lay["boot"][0] * SEC)
    f.write(uboot + bytes(BOOT_SECTORS * SEC - len(uboot)))
    progress(0.9, "Writing the partition table")
    mbr = make_mbr(total)
    f.seek(0)
    f.write(mbr)
    f.flush()
    try:
        os.fsync(f.fileno())
    except OSError:
        pass
    progress(0.95, "Checking what was written")
    f.seek(0)
    ok = f.read(SEC) == mbr
    f.seek(lay["data"][0] * SEC)
    ok = ok and f.read(SEC)[3:11] == b"EXFAT   "
    f.seek(lay["boot"][0] * SEC)
    ok = ok and f.read(-(-len(uboot) // SEC) * SEC)[:len(uboot)] == uboot
    if not ok:
        raise CardError("The card didn't keep what was written to it. It may be faulty or write-protected.")
    progress(1.0, "Card formatted")


# ---------------------------------------------------------------------------
# Finding cards:  [{"id", "name", "size", "mounts": [paths]}]
# ---------------------------------------------------------------------------
def human(n):
    return "%.0f GB" % (n / 1e9) if n >= 10e9 else "%.1f GB" % (n / 1e9)


def _linux_mounts():
    out = {}
    with open("/proc/self/mounts") as f:
        for line in f:
            dev, mp = line.split()[:2]
            if dev.startswith("/dev/"):
                mp = re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), mp)
                out.setdefault(os.path.realpath(dev), []).append(mp)
    return out


def _read(p):
    try:
        with open(p) as f:
            return f.read().strip()
    except OSError:
        return ""


def _linux_parts(name):
    return [p for p in sorted(os.listdir("/sys/block/" + name)) if p.startswith(name) and
            os.path.exists("/sys/block/%s/%s/partition" % (name, p))]


def _linux_cards():
    mounts, out = _linux_mounts(), []
    for name in sorted(os.listdir("/sys/block")):
        if not re.match(r"^(sd[a-z]+|mmcblk\d+)$", name):
            continue
        b = "/sys/block/" + name
        real = os.path.realpath(b)
        if name.startswith("mmcblk"):
            if _read(b + "/device/type") != "SD":       # built-in eMMC is not a card
                continue
        elif _read(b + "/removable") != "1" or "/usb" not in real:
            continue
        size = int(_read(b + "/size") or 0) * SEC
        if not MIN_BYTES <= size <= MAX_BYTES or _read(b + "/ro") == "1":
            continue
        ms = [m for d in [name] + _linux_parts(name) for m in mounts.get("/dev/" + d, [])]
        if any(m in ("/", "/usr", "/var", "/home", "/nix") or m.startswith("/boot") for m in ms):
            continue
        swap = _read("/proc/swaps")
        if "/dev/" + name in swap:
            continue
        model = " ".join(x for x in (_read(b + "/device/vendor"), _read(b + "/device/model") or _read(b + "/device/name")) if x)
        out.append({"id": "/dev/" + name, "name": model or "SD card", "size": size, "mounts": ms})
    return out


if WINDOWS:
    import ctypes
    from ctypes import wintypes
    import msvcrt

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateFileW.restype = wintypes.HANDLE
    k32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD,
                                wintypes.DWORD, wintypes.HANDLE]
    k32.DeviceIoControl.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD, wintypes.LPVOID,
                                    wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), wintypes.LPVOID]
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    BAD = wintypes.HANDLE(-1).value
    GENERIC_RW, SHARE_RW, OPEN_EXISTING = 0xC0000000, 3, 3
    IOCTL_PROPERTY, IOCTL_GEOMETRY, IOCTL_DEVNUM = 0x2D1400, 0x700A0, 0x2D1080
    IOCTL_UPDATE, FSCTL_LOCK, FSCTL_DISMOUNT, IOCTL_EJECT = 0x70140, 0x90018, 0x90020, 0x2D4808

    def _open(path, access=0):
        h = k32.CreateFileW(path, access, SHARE_RW, None, OPEN_EXISTING, 0, None)
        return None if h in (None, BAD) else h

    def _ioctl(h, code, inp=b"", outlen=0):
        out = ctypes.create_string_buffer(outlen or 1)
        n = wintypes.DWORD()
        ok = k32.DeviceIoControl(h, code, inp or None, len(inp), out if outlen else None, outlen, ctypes.byref(n), None)
        return out.raw[:n.value] if ok else None

    def _letters():
        """{disk number: [letters]}"""
        out = {}
        mask = k32.GetLogicalDrives()
        for i in range(26):
            if mask >> i & 1:
                c = chr(65 + i)
                h = _open(r"\\.\%s:" % c)
                if h:
                    r = _ioctl(h, IOCTL_DEVNUM, outlen=12)
                    k32.CloseHandle(h)
                    if r and len(r) == 12:
                        t, num, _ = struct.unpack("<III", r)
                        if t == 7:
                            out.setdefault(num, []).append(c)
        return out

    def _windows_cards():
        letters, out = _letters(), []
        system = os.environ.get("SystemDrive", "C:")[0].upper()
        for n in range(32):
            h = _open(r"\\.\PhysicalDrive%d" % n)
            if not h:
                continue
            p = _ioctl(h, IOCTL_PROPERTY, struct.pack("<III", 0, 0, 0), 1024)
            g = _ioctl(h, IOCTL_GEOMETRY, outlen=256)
            k32.CloseHandle(h)
            if not p or not g or len(p) < 36 or len(g) < 32:
                continue
            removable = p[10]
            vend, prod = struct.unpack_from("<II", p, 12)
            bus = struct.unpack_from("<I", p, 28)[0]
            size = struct.unpack_from("<q", g, 24)[0]
            bps = struct.unpack_from("<I", g, 20)[0]
            text = lambda o: p[o:].split(b"\0")[0].decode("latin-1").strip() if 0 < o < len(p) else ""
            # USB 7, SD 12, MMC 13; a USB hard disk reports itself as not removable
            if bus not in (7, 12, 13) or (bus == 7 and not removable) or bps != SEC:
                continue
            ls = letters.get(n, [])
            if system in ls or not MIN_BYTES <= size <= MAX_BYTES:
                continue
            out.append({"id": r"\\.\PhysicalDrive%d" % n, "name": (text(vend) + " " + text(prod)).strip() or "SD card",
                        "size": size, "mounts": [c + ":\\" for c in ls]})
        return out


def list_cards():
    return _windows_cards() if WINDOWS else _linux_cards()


# ---------------------------------------------------------------------------
# The part that runs with administrator rights
# ---------------------------------------------------------------------------
def helper_main(job_path):
    """`--write-card job.json`: checks the job against the real drive, then writes it."""
    with open(job_path, encoding="utf-8") as f:
        job = json.load(f)
    status = job.get("status")

    def say(**kw):
        line = json.dumps(kw)
        if status:
            with open(status, "a", encoding="utf-8") as s:
                s.write(line + "\n")
        else:
            print(line, flush=True)
    try:
        card = next((c for c in list_cards() if c["id"] == job["id"]), None)
        if not card or card["size"] != job["size"] or card["name"] != job["name"]:
            raise CardError("The card isn't the one that was chosen. Nothing was changed. Choose it again.")
        with open(job["uboot"], "rb") as f:
            uboot = f.read()
        prog = lambda p, m: say(p=p, msg=m)
        (_write_windows if WINDOWS else _write_linux)(card, uboot, prog)
        say(done=True)
        return 0
    except Exception as e:
        say(error=str(e) or repr(e))
        return 1


def _write_linux(card, uboot, prog):
    for m in sorted(card["mounts"], key=len, reverse=True):
        r = subprocess.run(["umount", m], capture_output=True, text=True)
        if r.returncode:
            raise CardError("The card is in use (%s). Close any window showing it and try again." % r.stderr.strip())
    fd = os.open(card["id"], os.O_RDWR | os.O_EXCL)
    with os.fdopen(fd, "r+b", buffering=0) as f:
        write_card(f, card["size"], uboot, prog)
        import fcntl
        for _ in range(10):
            try:
                fcntl.ioctl(f.fileno(), 0x125F)          # BLKRRPART: read the new partition table
                break
            except OSError:
                time.sleep(0.5)


def _write_windows(card, uboot, prog):
    held = []
    try:
        for m in card["mounts"]:
            h = _open(r"\\.\%s:" % m[0], GENERIC_RW)
            if not h:
                continue
            held.append(h)
            for _ in range(20):
                if _ioctl(h, FSCTL_LOCK) is not None:
                    break
                time.sleep(0.25)
            else:
                raise CardError("Drive %s is in use. Close any window showing it and try again." % m)
            _ioctl(h, FSCTL_DISMOUNT)
        h = _open(card["id"], GENERIC_RW)
        if not h:
            raise CardError("Windows won't open the card for writing (error %d)." % ctypes.get_last_error())
        with os.fdopen(msvcrt.open_osfhandle(h, os.O_RDWR | os.O_BINARY), "r+b", buffering=0) as f:
            write_card(f, card["size"], uboot, prog)
            _ioctl(h, IOCTL_UPDATE)
    finally:
        for h in held:
            k32.CloseHandle(h)


def self_command():
    return [sys.executable] if getattr(sys, "frozen", False) else [sys.executable, os.path.join(os.path.dirname(HERE), "run.py")]


def format_card(card, uboot_path, workdir, progress=lambda p, m: None):
    """Ask for administrator rights and write the card."""
    job = {"id": card["id"], "size": card["size"], "name": card["name"], "uboot": uboot_path}
    jp = os.path.join(workdir, "card_job.json")

    def handle(line):
        try:
            d = json.loads(line)
        except ValueError:
            return False
        if "error" in d:
            raise CardError(d["error"])
        if "p" in d:
            progress(d["p"], d["msg"])
        return bool(d.get("done"))

    if WINDOWS:
        job["status"] = os.path.join(workdir, "card_status.txt")
        open(job["status"], "w").close()
    with open(jp, "w", encoding="utf-8") as f:
        json.dump(job, f)
    cmd = self_command() + ["--write-card", jp]
    done = False
    if WINDOWS:
        class Info(ctypes.Structure):
            _fields_ = [("cbSize", wintypes.DWORD), ("fMask", wintypes.ULONG), ("hwnd", wintypes.HWND),
                        ("lpVerb", wintypes.LPCWSTR), ("lpFile", wintypes.LPCWSTR), ("lpParameters", wintypes.LPCWSTR),
                        ("lpDirectory", wintypes.LPCWSTR), ("nShow", ctypes.c_int), ("hInstApp", wintypes.HINSTANCE),
                        ("lpIDList", ctypes.c_void_p), ("lpClass", wintypes.LPCWSTR), ("hkeyClass", wintypes.HKEY),
                        ("dwHotKey", wintypes.DWORD), ("hIcon", wintypes.HANDLE), ("hProcess", wintypes.HANDLE)]
        i = Info(cbSize=ctypes.sizeof(Info), fMask=0x40, lpVerb="runas", lpFile=cmd[0],
                 lpParameters=subprocess.list2cmdline(cmd[1:]), nShow=0)
        if not ctypes.WinDLL("shell32", use_last_error=True).ShellExecuteExW(ctypes.byref(i)):
            raise CardError("Formatting a card needs administrator rights, and Windows didn't give them. Nothing was changed.")
        pos, over = 0, False
        while True:
            with open(job["status"], encoding="utf-8") as f:
                f.seek(pos)
                while True:
                    line = f.readline()
                    if not line.endswith("\n"):
                        break
                    done = handle(line) or done
                    pos = f.tell()
            if over or done:
                break
            over = k32.WaitForSingleObject(wintypes.HANDLE(i.hProcess), 200) == 0
        k32.CloseHandle(wintypes.HANDLE(i.hProcess))
    else:
        if os.geteuid() != 0:
            import shutil
            if not shutil.which("pkexec"):
                raise CardError("Formatting a card needs administrator rights. Install 'pkexec' (polkit), or start "
                                "this program with sudo.")
            cmd = ["pkexec"] + cmd
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        for line in p.stdout:
            done = handle(line) or done
        p.wait()
        if not done and p.returncode in (126, 127):
            raise CardError("Administrator rights weren't given. Nothing was changed.")
    if not done:
        raise CardError("Writing the card stopped early. Take it out, put it back in and try again.")


def wait_mounted(card, timeout=40):
    """The folder the freshly formatted card shows up at."""
    end = time.time() + timeout
    tried = 0
    while time.time() < end:
        time.sleep(1)
        cur = next((c for c in list_cards() if c["id"] == card["id"]), None)
        if not cur:
            continue
        for m in cur["mounts"]:
            try:
                os.listdir(m)
                return m
            except OSError:
                pass
        if not WINDOWS and time.time() > end - timeout + 4 and tried < 5:
            tried += 1
            name = os.path.basename(card["id"])
            for part in _linux_parts(name)[:1]:
                subprocess.run(["udisksctl", "mount", "--no-user-interaction", "-b", "/dev/" + part],
                               capture_output=True) if os.path.exists("/usr/bin/udisksctl") else None
    raise CardError("The card was formatted, but this computer didn't open it by itself. Take it out, put it back in, "
                    "then choose \"The card already has MiSTer on it\" and carry on from there.")


def eject(path):
    """Flush and release a card. True if it's safe to pull out."""
    if WINDOWS:
        h = _open(r"\\.\%s:" % path[0], GENERIC_RW)
        if not h:
            return False
        try:
            k32.FlushFileBuffers(wintypes.HANDLE(h))
            return (_ioctl(h, FSCTL_LOCK) is not None and _ioctl(h, FSCTL_DISMOUNT) is not None
                    and _ioctl(h, IOCTL_EJECT) is not None)
        finally:
            k32.CloseHandle(h)
    os.sync()
    dev = next((d for d, ms in _linux_mounts().items() if path.rstrip("/") in ms), None)
    if not dev:
        return False
    for cmd in (["udisksctl", "unmount", "--no-user-interaction", "-b", dev], ["umount", dev]):
        try:
            if subprocess.run(cmd, capture_output=True).returncode == 0:
                return True
        except OSError:
            pass
    return False
