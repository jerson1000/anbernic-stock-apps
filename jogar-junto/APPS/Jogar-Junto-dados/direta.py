"""Rede direta: um console cria um Wi-Fi próprio e o outro conecta, sem roteador.

Usa a segunda interface (wlan1) e a faixa 10.77.0.x, deixando o Wi-Fi de
casa (wlan0) como está. cleanup() desfaz tudo.
"""
import os
import subprocess
import time
from pathlib import Path

IFACE = "wlan1"
NET = "10.77.0"
HOST_IP = NET + ".1"
PASSWORD = "jogarjunto"
CONN = "jj-direto"
HOSTAPD_CONF = Path("/tmp/jj-hostapd.conf")
HOSTAPD_PID = Path("/tmp/jj-hostapd.pid")
HOSTAPD_LOG = Path("/tmp/jj-hostapd.log")

_log = print


def set_logger(fn):
    global _log
    _log = fn


def run(cmd, timeout=20, quiet=False):
    if not quiet:
        _log("$", " ".join(cmd))
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        _log("   tempo esgotado")
        return 124, ""
    except OSError as exc:
        _log("   erro", exc)
        return 127, ""
    out = (p.stdout + p.stderr).strip()
    if not quiet:
        if out:
            _log("   " + out.replace("\n", "\n   ")[:1200])
        _log("   código", p.returncode)
    return p.returncode, out


def mac_suffix():
    try:
        return Path("/sys/class/net/wlan0/address").read_text().strip().replace(":", "")[-4:].upper()
    except OSError:
        return "RG40"


def iface_ip(iface):
    _, out = run(["ip", "-4", "-o", "addr", "show", "dev", iface], timeout=5, quiet=True)
    for part in out.split():
        if "/" in part and part[0].isdigit():
            return part.split("/")[0]
    return ""


def home_channel():
    """Canal do Wi-Fi de casa, lido pela frequência que o wpa_cli informa."""
    _, out = run(["wpa_cli", "-i", "wlan0", "status"], timeout=5, quiet=True)
    for line in out.splitlines():
        if line.startswith("freq="):
            try:
                freq = int(line.split("=")[1])
            except ValueError:
                return ""
            if 2412 <= freq <= 2472:
                return str((freq - 2407) // 5)
    return ""


def _stop_hostapd():
    if HOSTAPD_PID.exists():
        try:
            os.kill(int(HOSTAPD_PID.read_text().strip()), 15)
        except (ValueError, OSError):
            pass
        try:
            HOSTAPD_PID.unlink()
        except OSError:
            pass
        time.sleep(1)


def _try_channel(ssid, channel):
    _stop_hostapd()
    HOSTAPD_CONF.write_text("\n".join([
        "interface=" + IFACE, "driver=nl80211", "ssid=" + ssid, "hw_mode=g",
        "channel=" + channel, "auth_algs=1", "wpa=2", "wpa_passphrase=" + PASSWORD,
        "wpa_key_mgmt=WPA-PSK", "rsn_pairwise=CCMP", "",
    ]))
    HOSTAPD_LOG.write_text("")
    run(["hostapd", "-B", "-P", str(HOSTAPD_PID), "-f", str(HOSTAPD_LOG), str(HOSTAPD_CONF)])
    ok = False
    for _ in range(16):
        text = HOSTAPD_LOG.read_text(errors="replace")
        if "AP-ENABLED" in text:
            ok = True
            break
        if "AP-DISABLED" in text or "Could not" in text or "failed" in text.lower():
            break
        time.sleep(0.5)
    _log("hostapd (canal %s):\n%s" % (channel, HOSTAPD_LOG.read_text(errors="replace")[-1500:]))
    return ok


def create():
    """Cria a rede neste console. Devolve (ok, ssid)."""
    ssid = "JogarJunto-" + mac_suffix()
    run(["nmcli", "dev", "set", IFACE, "managed", "no"])
    run(["ip", "link", "set", IFACE, "up"])
    run(["ip", "addr", "flush", "dev", IFACE])
    run(["ip", "addr", "add", HOST_IP + "/24", "brd", NET + ".255", "dev", IFACE])
    channels = []
    for ch in (home_channel(), "6", "1", "11"):
        if ch and ch not in channels:
            channels.append(ch)
    for ch in channels[:3]:
        if _try_channel(ssid, ch):
            return True, ssid
    cleanup()
    return False, ssid


def scan():
    """Lista as redes JogarJunto por perto, da mais forte para a mais fraca."""
    for _ in range(3):
        _, out = run(["nmcli", "-t", "-f", "SSID,SIGNAL", "dev", "wifi", "list", "--rescan", "yes"], 30)
        found = []
        for line in out.splitlines():
            parts = line.rsplit(":", 1)
            if parts[0].startswith("JogarJunto-") and parts[0] != "JogarJunto-" + mac_suffix():
                signal = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 0
                found.append((signal, parts[0]))
        if found:
            return [ssid for _, ssid in sorted(set(found), reverse=True)]
        time.sleep(2)
    return []


def join(ssid):
    """Conecta na rede de outro console. Devolve (ok, interface usada)."""
    last = int(mac_suffix()[-2:], 16) if mac_suffix() != "RG40" else 42
    my_ip = "%s.%d" % (NET, 10 + last % 200)
    for iface in (IFACE, "wlan0"):
        run(["nmcli", "con", "delete", CONN])
        if iface == IFACE:
            run(["nmcli", "dev", "set", IFACE, "managed", "yes"])
        run(["nmcli", "con", "add", "type", "wifi", "ifname", iface, "con-name", CONN,
             "autoconnect", "no", "ssid", ssid,
             "wifi-sec.key-mgmt", "wpa-psk", "wifi-sec.psk", PASSWORD,
             "ipv4.method", "manual", "ipv4.addresses", my_ip + "/24", "ipv6.method", "ignore"])
        code, _ = run(["nmcli", "con", "up", CONN], timeout=40)
        if code == 0 and iface_ip(iface).startswith(NET + "."):
            return True, iface
    cleanup()
    return False, ""


def cleanup():
    """Desfaz a rede direta (criada ou conectada) e garante o Wi-Fi de casa."""
    _stop_hostapd()
    run(["nmcli", "con", "down", CONN], timeout=10)
    run(["nmcli", "con", "delete", CONN], timeout=10)
    run(["ip", "addr", "flush", "dev", IFACE])
    run(["nmcli", "dev", "set", IFACE, "managed", "yes"])
    if not iface_ip("wlan0"):
        run(["nmcli", "networking", "on"])
        run(["nmcli", "dev", "connect", "wlan0"], timeout=30)
