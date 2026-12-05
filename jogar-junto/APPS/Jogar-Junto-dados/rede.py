"""Descoberta automática de consoles na mesma rede Wi-Fi.

Cada console envia a cada segundo um pequeno aviso (UDP broadcast) dizendo
quem é e se tem uma sala aberta. Os outros escutam e montam a lista.
"""
import json
import os
import socket
import subprocess
import threading
import time

PORT = 55440
APP = "jogar-junto"
VERSION = 1
EXPIRE = 4.0
EXTRA_TARGETS = [t for t in os.environ.get("JJ_EXTRA_TARGETS", "").split(",") if t]


def wifi_mac():
    for iface in ("wlan0", "wlan1"):
        try:
            with open("/sys/class/net/%s/address" % iface) as f:
                return f.read().strip()
        except OSError:
            continue
    return ""


def own_ip():
    """IP do console no Wi-Fi, ou "" se estiver desconectado."""
    try:
        out = subprocess.run(["ip", "-4", "-o", "addr", "show"], capture_output=True,
                             text=True, timeout=3).stdout
        for line in out.splitlines():
            parts = line.split()
            if "inet" in parts and not parts[1].startswith("lo"):
                return parts[parts.index("inet") + 1].split("/")[0]
    except (OSError, subprocess.SubprocessError):
        pass
    try:  # alternativa: pergunta ao sistema qual IP sairia para a rede
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))
        ip = s.getsockname()[0]
        s.close()
        return "" if ip.startswith("127.") else ip
    except OSError:
        return ""


def broadcasts():
    """Endereços de broadcast de todas as redes ativas (casa e rede direta)."""
    result = []
    try:
        out = subprocess.run(["ip", "-4", "-o", "addr", "show"], capture_output=True,
                             text=True, timeout=3).stdout
        for line in out.splitlines():
            parts = line.split()
            if "brd" in parts and not parts[1].startswith("lo"):
                result.append(parts[parts.index("brd") + 1])
    except (OSError, subprocess.SubprocessError):
        pass
    return result


DIRECT_PREFIX = "10.77.0."


class Lobby:
    def __init__(self, name):
        mac = wifi_mac().replace(":", "")
        self.id = mac or os.urandom(4).hex()
        self.name = name
        self.room = None          # dict com a sala aberta, ou None
        self.ip = own_ip()
        self.peers = {}           # id -> dados do outro console
        self.brds = broadcasts()
        self.lock = threading.Lock()
        self.error = ""
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        try:
            self.sock.bind(("", PORT))
        except OSError as exc:
            self.error = "Porta de rede ocupada (%s)" % exc
        self.sock.settimeout(1.0)
        threading.Thread(target=self._listen, daemon=True).start()
        threading.Thread(target=self._announce, daemon=True).start()

    def _targets(self):
        targets = ["255.255.255.255"] + self.brds
        if self.ip.count(".") == 3:
            targets.append(".".join(self.ip.split(".")[:3] + ["255"]))
        return list(dict.fromkeys(targets + EXTRA_TARGETS))

    def _announce(self):
        tick = 0
        while True:
            if tick % 3 == 0:
                self.ip = own_ip()   # o Wi-Fi pode conectar depois
                self.brds = broadcasts()
            tick += 1
            message = json.dumps(dict(app=APP, v=VERSION, id=self.id, name=self.name,
                                      ip=self.ip, room=self.room)).encode()
            for target in self._targets():
                try:
                    self.sock.sendto(message, (target, PORT))
                except OSError:
                    pass
            time.sleep(1.0)

    def _listen(self):
        while True:
            try:
                data, addr = self.sock.recvfrom(4096)
                info = json.loads(data.decode())
            except socket.timeout:
                continue
            except (OSError, ValueError):
                time.sleep(0.2)
                continue
            if info.get("app") != APP or info.get("id") == self.id:
                continue
            now = time.time()
            with self.lock:
                old = self.peers.get(info["id"], {})
                ips = {ip: t for ip, t in old.get("ips", {}).items() if now - t < EXPIRE}
                ips[addr[0]] = now
                info["ips"] = ips
                # prefere o caminho pela rede direta, quando existir
                direct = [ip for ip in ips if ip.startswith(DIRECT_PREFIX)]
                info["ip"] = direct[0] if direct else addr[0]
                info["seen"] = now
                self.peers[info["id"]] = info

    def list(self):
        now = time.time()
        with self.lock:
            alive = [p for p in self.peers.values() if now - p["seen"] < EXPIRE]
        # salas abertas primeiro, depois por nome
        return sorted(alive, key=lambda p: (p.get("room") is None, p.get("name", "")))
