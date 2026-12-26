"""Where the MiSTer's files are: an SD card in this computer, or a cabinet on the network.

Both look the same to the rest of the program. Paths are relative to /media/fat."""
import os
import posixpath
import shutil
import stat
import time

FAT = "/media/fat"


class TargetError(Exception):
    pass


class CardTarget:
    kind = "card"

    def __init__(self, root):
        self.root = root
        self.label = "SD card at " + root

    def _p(self, rel):
        return os.path.join(self.root, *rel.split("/"))

    def exists(self, rel):
        return os.path.exists(self._p(rel))

    def read(self, rel):
        with open(self._p(rel), "rb") as f:
            return f.read()

    def write(self, rel, data):
        """Write by way of a temporary file, so a pulled card never leaves half a settings file."""
        p = self._p(rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p + ".new", "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(p + ".new", p)

    def put(self, src, rel, progress=lambda n: None):
        p = self._p(rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        if os.path.exists(p) and os.path.getsize(p) == os.path.getsize(src) and _same(p, src):
            progress(os.path.getsize(src))
            return False
        with open(src, "rb") as a, open(p, "wb") as b:
            while True:
                d = a.read(1 << 20)
                if not d:
                    break
                b.write(d)
                progress(len(d))
        return True

    def names(self, rel):
        try:
            return os.listdir(self._p(rel))
        except OSError:
            return []

    def mkdir(self, rel):
        os.makedirs(self._p(rel), exist_ok=True)

    def free(self):
        return shutil.disk_usage(self.root).free

    def close(self):
        if hasattr(os, "sync"):
            os.sync()


def _same(a, b):
    with open(a, "rb") as x, open(b, "rb") as y:
        while True:
            p, q = x.read(1 << 20), y.read(1 << 20)
            if p != q:
                return False
            if not p:
                return True


class NetTarget:
    """A running MiSTer, over SSH (its own SSH server, user root)."""
    kind = "network"

    def __init__(self, host, user="root", password="1", port=22, known_key=None, root=FAT):
        import paramiko
        self.host, self.root = host, root
        self.label = "cabinet at " + host
        self.ssh = paramiko.SSHClient()
        self.ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        try:
            self.ssh.connect(host, port=port, username=user, password=password, timeout=8, banner_timeout=15,
                             auth_timeout=15, look_for_keys=False, allow_agent=False)
            self.key = self.ssh.get_transport().get_remote_server_key().get_base64()
            self.key_changed = bool(known_key and known_key != self.key)
            self.sftp = self.ssh.open_sftp()
            self.sftp.stat(root)
        except paramiko.AuthenticationException:
            raise TargetError("The MiSTer refused the SSH user name or password. (MiSTer's own are root and 1.)")
        except FileNotFoundError:
            raise TargetError("%s answered, but it isn't a MiSTer." % host)
        except Exception as e:
            raise TargetError("Can't reach the MiSTer at %s: %s" % (host, e or type(e).__name__))

    def _p(self, rel):
        return posixpath.join(self.root, rel)

    def exists(self, rel):
        try:
            self.sftp.stat(self._p(rel))
            return True
        except OSError:
            return False

    def read(self, rel):
        with self.sftp.open(self._p(rel), "rb") as f:
            f.prefetch()
            return f.read()

    def mkdir(self, rel):
        cur = self.root
        for part in [x for x in rel.split("/") if x]:
            cur = posixpath.join(cur, part)
            try:
                self.sftp.stat(cur)
            except OSError:
                self.sftp.mkdir(cur)

    def write(self, rel, data):
        self.mkdir(posixpath.dirname(rel))
        p = self._p(rel)
        with self.sftp.open(p + ".new", "wb") as f:
            f.write(data)
        self.sftp.posix_rename(p + ".new", p)

    def put(self, src, rel, progress=lambda n: None):
        size = os.path.getsize(src)
        try:
            if self.sftp.stat(self._p(rel)).st_size == size and size > 4 << 20:
                progress(size)                  # big ROMs already there aren't sent again
                return False
        except OSError:
            pass
        self.mkdir(posixpath.dirname(rel))
        last = [0]

        def cb(done, total):
            progress(done - last[0])
            last[0] = done
        self.sftp.put(src, self._p(rel) + ".new", callback=cb)
        self.sftp.posix_rename(self._p(rel) + ".new", self._p(rel))
        return True

    def names(self, rel):
        try:
            return self.sftp.listdir(self._p(rel))
        except OSError:
            return []

    def free(self):
        out = self.run("df -k %s | tail -1" % self.root)[1].split()
        return int(out[3]) * 1024 if len(out) > 3 else 0

    def run(self, cmd, line=None, timeout=30, stop=lambda: False):
        """(exit code, output). With `line`, each output line is passed on as it comes."""
        ch = self.ssh.get_transport().open_session()
        if line:
            ch.get_pty(term="linux", width=100, height=40)
        ch.set_combine_stderr(True)
        ch.exec_command(cmd)
        ch.settimeout(1.0)
        out, buf, end = [], "", time.time() + timeout
        import socket
        while True:
            try:
                d = ch.recv(65536)
                if not d:
                    break
                d = d.decode("utf-8", "replace")
                out.append(d)
                end = time.time() + timeout
                if line:
                    buf += d.replace("\r\n", "\n").replace("\r", "\n")
                    *whole, buf = buf.split("\n")
                    for x in whole:
                        line(x)
            except socket.timeout:
                if time.time() > end:
                    ch.close()
                    raise TargetError("The MiSTer stopped answering.")
            if stop():
                ch.close()
                raise TargetError("Stopped.")
        if line and buf:
            line(buf)
        return ch.recv_exit_status(), "".join(out)

    def alive(self):
        t = self.ssh.get_transport()
        return bool(t and t.is_active())

    def close(self):
        self.ssh.close()
