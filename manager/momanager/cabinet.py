"""Talking to the kiosk's remote control (the same one the phone page uses)."""
import concurrent.futures
import http.client
import json
import socket


class CabinetError(Exception):
    pass


class Cabinet:
    def __init__(self, host, port=8080):
        self.host, self.port, self.cookie = host, int(port), ""

    def _req(self, method, path, body=None, timeout=12, raw=False):
        c = http.client.HTTPConnection(self.host, self.port, timeout=timeout)
        try:
            h = {"Cookie": self.cookie} if self.cookie else {}
            data = json.dumps(body).encode() if body is not None else None
            if data:
                h["Content-Type"] = "application/json"
            c.request(method, path, data, h)
            r = c.getresponse()
            b = r.read()
            sc = r.getheader("Set-Cookie")
            if sc:
                self.cookie = sc.split(";")[0]
            if raw:
                return r.status, b
            try:
                return r.status, json.loads(b)
            except ValueError:
                raise CabinetError("%s answered, but it isn't a MisterOperator cabinet." % self.host)
        except (OSError, http.client.HTTPException) as e:
            raise CabinetError("The cabinet at %s isn't answering (%s)." % (self.host, e))
        finally:
            c.close()

    def login(self, pin):
        code, r = self._req("POST", "/api/login", {"pin": pin})
        if code != 200:
            raise CabinetError(r.get("error", "Wrong PIN"))

    def status(self):
        code, r = self._req("GET", "/api/status")
        if code == 401:
            raise CabinetError("The cabinet has signed this computer out. Connect again with the PIN.")
        return r

    def games(self):
        return self._req("GET", "/api/games", timeout=30)[1].get("games", [])

    def art(self, gid):
        code, b = self._req("GET", "/api/art?id=%d" % gid, raw=True)
        return b if code == 200 else None

    def act(self, action, **kw):
        code, r = self._req("POST", "/api/action", dict(kw, action=action), timeout=15)
        if code == 401:
            raise CabinetError(r.get("error", "Not signed in"))
        return bool(r.get("ok")), r.get("message") or r.get("error", "")


def my_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        return s.getsockname()[0]
    except OSError:
        return ""
    finally:
        s.close()


def is_cabinet(ip, port=8080, timeout=0.6):
    c = http.client.HTTPConnection(ip, port, timeout=timeout)
    try:
        c.request("GET", "/api/session")
        r = c.getresponse()
        return r.status == 200 and "MisterOperator" in (r.getheader("Server") or "") and b"signed_in" in r.read()
    except (OSError, http.client.HTTPException):
        return False
    finally:
        c.close()


def find_cabinets(port=8080, ip=None):
    """Addresses on this computer's own network that answer as a MisterOperator remote."""
    ip = ip or my_ip()
    if not ip or ip.startswith("127."):
        return []
    base = ip.rsplit(".", 1)[0]
    with concurrent.futures.ThreadPoolExecutor(64) as ex:
        hosts = ["%s.%d" % (base, i) for i in range(1, 255)]
        return [h for h, ok in zip(hosts, ex.map(lambda h: is_cabinet(h, port), hosts)) if ok]
