"""Jogar Junto — multiplayer em rede local para o Anbernic RG40XX H (sistema original).

Um console cria a sala escolhendo o jogo; o outro vê a sala aparecer sozinha
na lista e entra com A. Por baixo, o app abre o RetroArch com netplay ou o
PPSSPP no modo ad hoc, já configurados para a rede local.
"""
import os
import re
import socket
import subprocess
import time
import zlib
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

import controle
import direta
import fb
import rede

HERE = Path(__file__).resolve().parent
LOG = HERE.parent / "Jogar-Junto-log.txt"

RETRO = Path("/mnt/vendor/deep/retro")
RABIN = RETRO / "retroarch"
CORES = RETRO / "cores"
RA_CFG_DIR = Path("/.config/retroarch")
PPSSPP_DIR = Path("/mnt/vendor/deep/ppsspp")
PPSSPP_BIN = PPSSPP_DIR / "PPSSPPSDL"
PPSSPP_INI = PPSSPP_DIR / "PSP" / "SYSTEM" / "ppsspp.ini"
PPSSPP_BACKUP = HERE / "ppsspp.ini.original"
DIRECT_MARK = Path("/tmp/jj-direta.ativa")
ROM_ROOTS = [Path("/mnt/mmc/Roms"), Path("/mnt/sdcard/Roms")]
NETPLAY_PORT = 55435
LIBS = "/usr/lib32:/usr/lib:/mnt/vendor/lib"

# pasta, nome na tela, core (None = PSP), extensões aceitas
SYSTEMS = [
    ("SFC", "Super Nintendo", "snes9x2005_plus_libretro.so", "sfc smc fig swc zip 7z"),
    ("MD", "Mega Drive", "genesis_plus_gx_libretro.so", "md gen smd bin zip 7z"),
    ("FC", "NES / Famicom", "fceumm_libretro.so", "nes unf zip 7z"),
    ("FBNEO", "Arcade (FBNeo)", "fbneo_libretro.so", "zip 7z"),
    ("CPS1", "Arcade CPS1", "fbneo_libretro.so", "zip 7z"),
    ("CPS2", "Arcade CPS2", "fbneo_libretro.so", "zip 7z"),
    ("CPS3", "Arcade CPS3", "fbneo_libretro.so", "zip 7z"),
    ("NEOGEO", "Neo Geo", "fbneo_libretro.so", "zip 7z"),
    ("MAME", "Arcade (MAME 2003+)", "mame2003_plus_libretro.so", "zip 7z"),
    ("SMS", "Master System", "genesis_plus_gx_libretro.so", "sms zip 7z"),
    ("PCE", "PC Engine", "mednafen_pce_fast_libretro.so", "pce zip 7z"),
    ("PS", "PlayStation (experimental)", "pcsx_rearmed_libretro.so", "cue pbp chd m3u"),
    ("PSP", "PSP (ad hoc)", None, "iso cso pbp chd"),
]

W, H = 640, 480
BG, PANEL, PANEL2 = (15, 15, 18), (30, 32, 38), (44, 48, 56)
TEXT, SUB, MUTED = (241, 241, 241), (182, 188, 197), (139, 145, 155)
ACCENT, GREEN, WARN = (64, 156, 255), (76, 201, 120), (255, 184, 77)
FOOT_Y = 454


def log(*parts):
    try:
        with open(LOG, "a") as f:
            f.write(time.strftime("%H:%M:%S ") + " ".join(str(p) for p in parts) + "\n")
    except OSError:
        pass


# ------------------------------------------------------------------ texto

@lru_cache(maxsize=24)
def font(size, bold=False):
    try:
        return ImageFont.truetype(str(HERE / ("Inter-SemiBold.otf" if bold else "Inter-Regular.otf")), size)
    except OSError:
        return ImageFont.load_default()


def fit(text, f, width):
    if f.getlength(text) <= width:
        return text
    while text and f.getlength(text + "…") > width:
        text = text[:-1]
    return text.rstrip() + "…"


def nice_name(filename):
    name = Path(filename).stem
    return re.sub(r"\s+", " ", name.replace("_", " ")).strip()


# ------------------------------------------------------------------ jogos

def systems_available():
    result = []
    for folder, label, core, exts in SYSTEMS:
        if core and not (CORES / core).exists():
            continue
        if core is None and not PPSSPP_BIN.exists():
            continue
        games = list_games(folder, exts)
        if games:
            result.append(dict(folder=folder, label=label, core=core, exts=exts, games=games))
    return result


def list_games(folder, exts):
    allowed = {"." + e for e in exts.split()}
    found = {}
    for root in ROM_ROOTS:
        try:
            entries = os.listdir(root / folder)
        except OSError:
            continue
        for name in entries:
            if name.startswith(".") or Path(name).suffix.lower() not in allowed:
                continue
            path = root / folder / name
            if path.is_file() and name not in found:
                found[name] = str(path)
    return sorted(found.items(), key=lambda item: item[0].lower())


def fingerprint(path):
    """Tamanho + CRC32 do arquivo, para conferir se os dois têm a mesma ROM."""
    size = os.path.getsize(path)
    if size > 64 * 1024 * 1024:  # ISOs grandes de PSP: só o tamanho
        return dict(size=size, crc="")
    crc = 0
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            crc = zlib.crc32(chunk, crc)
    return dict(size=size, crc="%08x" % crc)


def wait_for_room(ip, port, seconds):
    """Confere se o RetroArch do outro console já está aceitando conexão."""
    end = time.time() + seconds
    while time.time() < end:
        try:
            with socket.create_connection((ip, port), timeout=1.5):
                return True
        except OSError:
            time.sleep(0.7)
    return False


def find_game(folder, filename):
    for root in ROM_ROOTS:
        path = root / folder / filename
        if path.is_file():
            return str(path)
    return ""


# ------------------------------------------------------------------ emuladores

def run_logged(cmd, cwd):
    env = dict(os.environ)
    env["LD_LIBRARY_PATH"] = LIBS + (":" + env["LD_LIBRARY_PATH"] if env.get("LD_LIBRARY_PATH") else "")
    env.setdefault("HOME", "/")
    log("executando:", " ".join(cmd))
    with open(LOG, "a") as out:
        code = subprocess.call(cmd, cwd=cwd, env=env, stdout=out, stderr=out)
    log("saiu com código", code)
    return code


def retroarch(system, rom, host_ip=None, nick="Jogador"):
    cfg = RA_CFG_DIR / ("retroarch_%s.cfg" % system["folder"])
    if not cfg.exists():
        cfg = RA_CFG_DIR / "retroarch.cfg"
    extra = HERE / "netplay-local.cfg"
    extra.write_text("\n".join([
        'netplay_public_announce = "false"',
        'netplay_nat_traversal = "false"',
        'netplay_use_mitm_server = "false"',
        'netplay_ip_port = "%d"' % NETPLAY_PORT,
        'netplay_nickname = "%s"' % nick,
        'savestate_auto_load = "false"',
    ]) + "\n")
    cmd = [str(RABIN), "-v", "-c", str(cfg), "--appendconfig", str(extra),
           "-L", str(CORES / system["core"]), "--port", str(NETPLAY_PORT), "--nick", nick]
    cmd += ["--connect", host_ip] if host_ip else ["--host"]
    cmd.append(rom)
    return run_logged(cmd, str(RETRO))


def set_ini_network(path, values):
    lines = path.read_text(errors="replace").splitlines()
    out, section, seen = [], "", set()
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            if section == "[Network]":
                out += ["%s = %s" % (k, v) for k, v in values.items() if k not in seen]
            section = stripped
        key = stripped.split("=", 1)[0].strip() if "=" in stripped else ""
        if section == "[Network]" and key in values:
            out.append("%s = %s" % (key, values[key]))
            seen.add(key)
        else:
            out.append(line)
    if section == "[Network]":
        out += ["%s = %s" % (k, v) for k, v in values.items() if k not in seen]
    path.write_text("\n".join(out) + "\n")


def restore_ppsspp():
    if PPSSPP_BACKUP.exists():
        PPSSPP_INI.write_bytes(PPSSPP_BACKUP.read_bytes())
        PPSSPP_BACKUP.unlink()
        os.sync()


def ppsspp(rom, server_ip, hosting):
    if not PPSSPP_BACKUP.exists():
        PPSSPP_BACKUP.write_bytes(PPSSPP_INI.read_bytes())
    set_ini_network(PPSSPP_INI, {
        "EnableWlan": "True",
        "EnableAdhocServer": "True" if hosting else "False",
        "proAdhocServer": server_ip,
        "EnableUPnP": "False",
    })
    os.sync()
    try:
        return run_logged([str(PPSSPP_BIN), rom], str(PPSSPP_DIR))
    finally:
        restore_ppsspp()


# ------------------------------------------------------------------ app

class App:
    def __init__(self):
        restore_ppsspp()  # se o app fechou no meio de uma partida de PSP
        direta.set_logger(log)
        if DIRECT_MARK.exists():  # rede direta que ficou ligada de uma vez anterior
            direta.cleanup()
            DIRECT_MARK.unlink()
        self.direct = None    # {"role": "host"/"cliente", "ssid": ..., "ip": ...}
        mac = rede.wifi_mac().replace(":", "").upper()
        self.nick = "Console " + (mac[-4:] if mac else "RG40")
        self.lobby = rede.Lobby(self.nick)
        self.screen = "lobby"
        self.pos = {"lobby": 0, "systems": 0, "games": 0}
        self.systems = []
        self.system = None
        self.message = None   # (título, texto) para a tela de aviso
        self.pending = None   # console com sala aberta (tela de confirmação)
        self.last_frame = None

    # --- desenho comum
    def frame(self, title, subtitle=""):
        image = Image.new("RGB", (W, H), BG)
        d = ImageDraw.Draw(image)
        d.rounded_rectangle((16, 12, 46, 36), 7, fill=ACCENT)
        d.ellipse((22, 20, 29, 27), fill=BG)
        d.ellipse((33, 20, 40, 27), fill=BG)
        d.text((56, 11), title, font=font(19, True), fill=TEXT)
        ip = self.lobby.ip
        if self.direct:
            status = "%s · Rede direta %s" % (self.nick, self.direct["ip"])
            color = ACCENT
        else:
            status = ("%s · %s" % (self.nick, ip)) if ip else "Wi-Fi desconectado"
            color = GREEN if ip else WARN
        d.text((W - 16, 16), status, font=font(13), fill=color, anchor="ra")
        if subtitle:
            d.text((16, 46), subtitle, font=font(14), fill=SUB)
        return image, d

    def footer(self, d, hints, right="B Voltar"):
        d.rectangle((0, FOOT_Y, W, H), fill=(22, 23, 27))
        x = 16
        for hint in hints:
            d.text((x, FOOT_Y + 6), hint, font=font(12), fill=MUTED)
            x += int(font(12).getlength(hint)) + 18
        d.text((W - 16, FOOT_Y + 6), right, font=font(12), fill=MUTED, anchor="ra")

    def list_rows(self, image, d, rows, index, top=76, row_h=52, visible=7):
        """rows: lista de (título, detalhe, cor_do_detalhe)."""
        first = max(0, min(index - visible // 2, len(rows) - visible))
        for slot, (title, detail, color) in enumerate(rows[first:first + visible]):
            y = top + slot * (row_h + 2)
            active = first + slot == index
            d.rounded_rectangle((12, y, W - 12, y + row_h - 2), 9,
                                fill=PANEL2 if active else PANEL,
                                outline=TEXT if active else PANEL, width=2)
            d.text((26, y + 6), fit(title, font(16, True), W - 120), font=font(16, True), fill=TEXT)
            if detail:
                d.text((26, y + 27), fit(detail, font(13), W - 80), font=font(13), fill=color)
        if len(rows) > visible:
            d.text((W - 22, top + visible * (row_h + 2) - 2), "%d/%d" % (index + 1, len(rows)),
                   font=font(12), fill=MUTED, anchor="ra")

    # --- telas
    def render(self):
        return getattr(self, "render_" + self.screen)()

    def render_lobby(self):
        image, d = self.frame("Jogar Junto", "Consoles na mesma rede Wi-Fi")
        peers = self.lobby.list()
        rows = []
        for p in peers:
            room = p.get("room")
            if room:
                rows.append((p.get("name", "Console"), "Sala aberta · %s · A para entrar" % room["title"], GREEN))
            else:
                rows.append((p.get("name", "Console"), "No menu do Jogar Junto", MUTED))
        if rows:
            self.pos["lobby"] = min(self.pos["lobby"], len(rows) - 1)
            self.list_rows(image, d, rows, self.pos["lobby"])
        else:
            dots = "." * (int(time.time()) % 3 + 1)
            d.text((40, 170), "Procurando consoles" + dots, font=font(21, True), fill=TEXT)
            tips = ["Abra o Jogar Junto no outro console também.",
                    "Os dois precisam estar no mesmo Wi-Fi.",
                    "Ou aperte X para criar uma sala e esperar o amigo."]
            if not self.lobby.ip and not self.direct:
                tips = ["Este console não está conectado a nenhuma rede.",
                        "Aperte Y para usar a Rede direta, sem roteador."]
            for n, tip in enumerate(tips):
                d.text((40, 210 + n * 24), tip, font=font(15), fill=SUB)
        if self.lobby.error:
            d.text((16, 430), fit(self.lobby.error, font(12), W - 32), font=font(12), fill=WARN)
        self.footer(d, ["↕ Escolher", "A Entrar na sala", "X Criar sala", "Y Rede direta"], "B Sair")
        return image

    def render_systems(self):
        image, d = self.frame("Criar sala", "Escolha o sistema")
        rows = [(s["label"], ("1 jogo" if len(s["games"]) == 1 else "%d jogos" % len(s["games"])), MUTED) for s in self.systems]
        if rows:
            self.list_rows(image, d, rows, self.pos["systems"])
        else:
            d.text((40, 200), "Nenhum jogo compatível encontrado.", font=font(18, True), fill=TEXT)
        self.footer(d, ["↕ Escolher", "A Confirmar"])
        return image

    def render_games(self):
        system = self.system
        image, d = self.frame("Criar sala", system["label"])
        rows = [(nice_name(name), "", MUTED) for name, _ in system["games"]]
        self.list_rows(image, d, rows, self.pos["games"], row_h=36, visible=9)
        self.footer(d, ["↕ Escolher", "←→ Pular 10", "L1/R1 Letra", "A Abrir sala"])
        return image

    def render_direta(self):
        image, d = self.frame("Rede direta", "Jogar sem roteador: um console cria o Wi-Fi e o outro conecta")
        if self.direct:
            role = "criou a rede" if self.direct["role"] == "host" else "está conectado na rede"
            d.text((40, 120), "Ligada", font=font(21, True), fill=ACCENT)
            d.text((40, 158), "Este console %s %s" % (role, self.direct["ssid"]), font=font(15), fill=SUB)
            d.text((40, 182), "IP na rede direta: %s" % self.direct["ip"], font=font(15), fill=SUB)
            d.text((40, 230), "Volte (B) e use o Jogar Junto normalmente:", font=font(15), fill=TEXT)
            d.text((40, 254), "as salas aparecem na lista pela rede direta.", font=font(15), fill=TEXT)
            self.footer(d, ["A Desligar a rede direta"], "B Voltar")
        else:
            lines = [("1.", "Em UM console, aperte A para criar a rede."),
                     ("2.", "No outro, aperte X para conectar nela."),
                     ("3.", "Volte para a lista e crie ou entre na sala.")]
            for n, (num, text) in enumerate(lines):
                d.text((40, 130 + n * 32), num, font=font(16, True), fill=ACCENT)
                d.text((66, 130 + n * 32), text, font=font(16), fill=TEXT)
            d.text((40, 260), "O Wi-Fi de casa continua ligado.", font=font(14), fill=SUB)
            d.text((40, 282), "Ao sair do Jogar Junto, a rede direta é desligada.", font=font(14), fill=SUB)
            self.footer(d, ["A Criar rede aqui", "X Conectar na rede do outro"], "B Voltar")
        return image

    def render_confirm(self):
        peer = self.pending
        room = peer["room"]
        image, d = self.frame("Já tem uma sala aberta")
        d.text((40, 120), peer.get("name", "Console"), font=font(21, True), fill=TEXT)
        d.text((40, 156), "está esperando você em:", font=font(15), fill=SUB)
        d.text((40, 184), fit(room["title"], font(19, True), W - 80), font=font(19, True), fill=GREEN)
        d.text((40, 214), room["label"], font=font(15), fill=SUB)
        d.text((40, 272), "Para jogarem juntos, só UM console cria a sala.", font=font(15), fill=WARN)
        d.text((40, 296), "O outro entra nela.", font=font(15), fill=WARN)
        self.footer(d, ["A Entrar nessa sala", "X Criar outra mesmo assim"], "B Voltar")
        return image

    def render_message(self):
        title, body = self.message
        image, d = self.frame("Jogar Junto")
        d.text((40, 150), title, font=font(21, True), fill=TEXT)
        y = 190
        for line in body.split("\n"):
            d.text((40, y), fit(line, font(15), W - 80), font=font(15), fill=SUB)
            y += 24
        self.footer(d, [], "B Voltar")
        return image

    def render_starting(self):
        title, body = self.message
        image, d = self.frame("Jogar Junto")
        d.text((40, 170), fit(title, font(21, True), W - 80), font=font(21, True), fill=TEXT)
        for n, line in enumerate(body.split("\n")):
            d.text((40, 212 + n * 24), fit(line, font(15), W - 80), font=font(15), fill=SUB)
        return image

    def present(self, force=False):
        image = self.render()
        data = image.tobytes()
        if force or data != self.last_frame:
            fb.show(image)
            self.last_frame = data

    # --- ações
    def open_room(self):
        system = self.system
        filename, path = system["games"][self.pos["games"]]
        title = nice_name(filename)
        if system["core"] is None and not self.my_ip():
            self.show_message("Sem Wi-Fi", "Conecte o Wi-Fi antes de criar uma sala de PSP.")
            return
        self.start_screen("Preparando a sala…", title)
        room = dict(folder=system["folder"], label=system["label"], core=system["core"],
                    file=filename, title=title, port=NETPLAY_PORT, **fingerprint(path))
        log("sala:", room)
        self.lobby.room = room
        self.message = ("Sala aberta: " + title,
                        "No OUTRO console, NÃO crie sala:\n"
                        "abra o Jogar Junto, selecione “%s” e aperte A." % self.nick)
        self.screen = "starting"
        self.present(force=True)
        time.sleep(3.5)
        try:
            if system["core"] is None:
                ppsspp(path, self.my_ip(), hosting=True)
            else:
                retroarch(system, path, nick=self.nick)
        finally:
            self.lobby.room = None
            self.back_from_game()
        self.screen = "lobby"

    def join(self, peer):
        room = peer.get("room")
        if not room:
            self.show_message("Ainda não tem sala",
                              "%s está no menu.\nPeça para ele apertar X e escolher um jogo." % peer.get("name"))
            return
        path = find_game(room["folder"], room["file"])
        if not path:
            self.show_message("Você não tem esse jogo",
                              "Falta o arquivo:\n%s\nCopie a mesma ROM para Roms/%s nos dois consoles."
                              % (room["file"], room["folder"]))
            return
        self.start_screen("Conferindo o jogo…", room["title"])
        mine = fingerprint(path)
        log("entrar:", peer.get("name"), peer.get("ip"), room, "meu arquivo:", mine)
        if room.get("size") and (mine["size"] != room["size"] or
                                 (mine["crc"] and room.get("crc") and mine["crc"] != room["crc"])):
            self.show_message("O jogo é diferente do dele",
                              "Mesmo nome, mas o arquivo não é igual:\n"
                              "seu: %d bytes %s · dele: %d bytes %s\n"
                              "Copie a ROM de um console para o outro."
                              % (mine["size"], mine["crc"], room["size"], room.get("crc", "")))
            return
        if room["core"] is not None:
            self.start_screen("Conectando…", "Procurando a sala de %s" % peer.get("name"))
            candidates = [peer["ip"]] + [ip for ip in peer.get("ips", {}) if ip != peer["ip"]]
            reached = ""
            for ip in candidates:
                if wait_for_room(ip, room.get("port", NETPLAY_PORT), 12 if ip == peer["ip"] else 5):
                    reached = ip
                    break
            log("candidatos:", candidates, "respondeu:", reached or "nenhum")
            if reached:
                peer = dict(peer, ip=reached)
            else:
                log("sala não respondeu em", candidates)
                self.show_message("A sala não respondeu",
                                  "%s precisa estar mostrando “Aguardando pelo cliente”.\n"
                                  "Se estiver, o roteador pode estar bloqueando a conexão\n"
                                  "entre aparelhos. Tente pela Rede direta (Y)." % peer.get("name"))
                return
        self.start_screen("Entrando na sala…", "%s · %s" % (room["title"], peer.get("name")))
        try:
            if room["core"] is None:
                ppsspp(path, peer["ip"], hosting=False)
            else:
                retroarch(dict(folder=room["folder"], core=room["core"]), path,
                          host_ip=peer["ip"], nick=self.nick)
        finally:
            self.back_from_game()

    def start_screen(self, title, body):
        self.message = (title, body)
        self.screen = "starting"
        self.present(force=True)
        time.sleep(0.6)

    def back_from_game(self):
        fb.reset()
        controle.flush()
        self.screen = "lobby"
        self.last_frame = None

    def show_message(self, title, body):
        self.message = (title, body)
        self.screen = "message"

    def jump_letter(self, direction):
        games = self.system["games"]
        index = self.pos["games"]
        letter = lambda i: nice_name(games[i][0])[:1].upper()
        current = letter(index)
        i = index
        while 0 <= i + direction < len(games):
            i += direction
            if letter(i) != current:
                if direction < 0:  # vai para o começo do bloco anterior
                    target = letter(i)
                    while i > 0 and letter(i - 1) == target:
                        i -= 1
                break
        self.pos["games"] = i

    def my_ip(self):
        return self.direct["ip"] if self.direct else self.lobby.ip

    def direct_create(self):
        self.start_screen("Criando a rede direta…", "Pode levar uns 10 segundos")
        ok, ssid = direta.create()
        if ok:
            DIRECT_MARK.write_text("host")
            self.direct = dict(role="host", ssid=ssid, ip=direta.HOST_IP)
            self.show_message("Rede %s criada" % ssid,
                              "No outro console: Jogar Junto > Y Rede direta > X Conectar.\n"
                              "Depois os dois aparecem na lista normalmente.")
        else:
            self.show_message("Este console não conseguiu criar a rede",
                              "Crie a rede no OUTRO console e aqui use X Conectar.\n"
                              "Detalhes no Jogar-Junto-log.txt.")

    def direct_join(self):
        self.start_screen("Procurando redes JogarJunto…", "Pode levar até 30 segundos")
        found = direta.scan()
        if not found:
            self.show_message("Nenhuma rede encontrada",
                              "No outro console: Jogar Junto > Y Rede direta > A Criar.\n"
                              "Depois tente de novo aqui.")
            return
        ssid = found[0]
        self.start_screen("Conectando em %s…" % ssid, "Pode levar até 40 segundos")
        ok, iface = direta.join(ssid)
        if ok:
            DIRECT_MARK.write_text("cliente")
            self.direct = dict(role="cliente", ssid=ssid, ip=direta.iface_ip(iface))
            self.screen = "lobby"
        else:
            self.show_message("Não consegui conectar em %s" % ssid,
                              "Confira se a rede ainda está ligada no outro console.\n"
                              "Detalhes no Jogar-Junto-log.txt.")

    def direct_off(self):
        self.start_screen("Desligando a rede direta…", "Voltando ao Wi-Fi de casa")
        direta.cleanup()
        if DIRECT_MARK.exists():
            DIRECT_MARK.unlink()
        self.direct = None
        self.screen = "lobby"

    def choose_system(self):
        self.start_screen("Procurando jogos…", "Lendo as pastas de ROMs dos cartões")
        self.systems = systems_available()
        self.screen = "systems"

    def handle(self, button, value):
        screen = self.screen
        if screen == "lobby":
            peers = self.lobby.list()
            if button in ("B", "MENU"):
                if self.direct:
                    self.direct_off()
                return False
            if button == "Y":
                self.screen = "direta"
            elif button == "DY" and peers:
                self.pos["lobby"] = max(0, min(self.pos["lobby"] - value, len(peers) - 1))
            elif button == "A" and peers:
                self.join(peers[min(self.pos["lobby"], len(peers) - 1)])
            elif button == "X":
                open_rooms = [p for p in peers if p.get("room")]
                if open_rooms:
                    self.pending = open_rooms[0]
                    self.screen = "confirm"
                else:
                    self.choose_system()
        elif screen == "systems":
            if button == "B":
                self.screen = "lobby"
            elif button == "DY" and self.systems:
                self.pos["systems"] = max(0, min(self.pos["systems"] - value, len(self.systems) - 1))
            elif button == "A" and self.systems:
                self.system = self.systems[self.pos["systems"]]
                self.pos["games"] = 0
                self.screen = "games"
        elif screen == "games":
            total = len(self.system["games"])
            if button == "B":
                self.screen = "systems"
            elif button == "DY":
                self.pos["games"] = (self.pos["games"] - value) % total
            elif button == "DX":
                self.pos["games"] = max(0, min(self.pos["games"] + 10 * value, total - 1))
            elif button in ("L1", "R1"):
                self.jump_letter(1 if button == "R1" else -1)
            elif button == "A":
                self.open_room()
        elif screen == "direta":
            if button == "B":
                self.screen = "lobby"
            elif button == "A":
                if self.direct:
                    self.direct_off()
                else:
                    self.direct_create()
            elif button == "X" and not self.direct:
                self.direct_join()
        elif screen == "confirm":
            if button == "A":
                self.join(self.pending)
                if self.screen == "confirm":
                    self.screen = "lobby"
            elif button == "X":
                self.choose_system()
            elif button == "B":
                self.screen = "lobby"
        elif screen == "message":
            if button in ("B", "A"):
                self.screen = "lobby"
        return True

    def run(self):
        while True:
            self.present()
            event = controle.poll(0.5)
            if event and not self.handle(*event):
                return


def main():
    log("Jogar Junto iniciado")
    App().run()


if __name__ == "__main__":
    main()
