"""YouTube TV para o Anbernic RG40XX H (firmware original).

Tela no estilo "YouTube na TV": destaque grande do vídeo em foco no topo e
prateleiras horizontais embaixo. Navegação só com direcional e botões.

  ↑ ↓      troca de prateleira          ← →   anda dentro da prateleira
  A        assistir                     X     buscar
  Y        salvar / remover favorito    L1 R1 troca de aba
  B/MENU   sair
"""

import html
import json
import threading
from concurrent.futures import ThreadPoolExecutor, wait
from functools import lru_cache
from io import BytesIO
from pathlib import Path

import requests
from PIL import Image, ImageDraw, ImageFont, ImageOps

import buttoninput
import display
import kb
from console_player import play_video

W, H = 640, 480
FAVORITES = Path("favoritos-console.json")
TABS = ["Início", "Busca", "Biblioteca"]

# Paleta
BG = (15, 15, 18)
CHIP = (36, 38, 44)
FOOT = (22, 23, 27)
TEXT = (241, 241, 241)
SUB = (182, 188, 197)
MUTED = (139, 145, 155)
RED = (255, 48, 70)
PLACE = (44, 48, 56)

# Geometria
MARGIN = 16
HERO_Y = 44
HERO_SIZE = (288, 162)
CARD_SIZE = (140, 79)
CARD_STEP = 150
ROWS = ((214, 236), (328, 350))  # (y do título, y dos cartões) de cada prateleira visível
FOOT_Y = 454


# ---------------------------------------------------------------- texto

@lru_cache(maxsize=24)
def font(size, bold=False):
    name = "Inter-SemiBold.otf" if bold else "Inter-Regular.otf"
    try:
        return ImageFont.truetype(name, size)
    except OSError:
        return ImageFont.truetype("JetBrainsMono-Regular.ttf", size)


def ellipsize(text, f, width):
    if f.getlength(text) <= width:
        return text
    while text and f.getlength(text + "…") > width:
        text = text[:-1]
    return text.rstrip() + "…"


def wrap(text, f, width, max_lines):
    lines, current = [], ""
    for word in text.split():
        candidate = (current + " " + word).strip()
        if f.getlength(candidate) <= width:
            current = candidate
            continue
        if current:
            lines.append(current)
        current = word
        while f.getlength(current) > width:  # palavra maior que a linha
            cut = len(current)
            while cut > 1 and f.getlength(current[:cut]) > width:
                cut -= 1
            lines.append(current[:cut])
            current = current[cut:]
    if current:
        lines.append(current)
    if len(lines) > max_lines:
        rest = " ".join(lines[max_lines - 1:])
        lines = lines[:max_lines - 1] + [ellipsize(rest + " …", f, width)]
    return lines


# ---------------------------------------------------------------- miniaturas

_raw = {}        # url -> Image (ou None se falhou)
_pending = {}    # url -> Future
_lock = threading.Lock()
_pool = ThreadPoolExecutor(max_workers=4)


def _download(url):
    image = None
    try:
        response = requests.get(url, timeout=(3, 6))
        response.raise_for_status()
        image = Image.open(BytesIO(response.content)).convert("RGB")
        image.load()
    except Exception:
        image = None
    with _lock:
        _raw[url] = image
        _pending.pop(url, None)
        while len(_raw) > 150:  # limita a memória usada
            _raw.pop(next(iter(_raw)))
    return image


def request_thumb(url):
    """Agenda o download; devolve o Future se ainda não estiver pronto."""
    if not url:
        return None
    with _lock:
        if url in _raw:
            return None
        future = _pending.get(url)
        if future is None:
            future = _pending[url] = _pool.submit(_download, url)
        return future


@lru_cache(maxsize=96)
def _sized(url, size, image_id):
    with _lock:
        image = _raw.get(url)
    return ImageOps.fit(image, size, Image.LANCZOS)


def cached_thumb(url, size):
    with _lock:
        image = _raw.get(url)
    if image is None:
        return None
    return _sized(url, size, id(image))


@lru_cache(maxsize=8)
def round_mask(size, radius):
    mask = Image.new("L", size, 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, size[0] - 1, size[1] - 1), radius, fill=255)
    return mask


def paste_thumb(canvas, url, size, xy, radius, urls):
    urls.append(url)
    thumb = cached_thumb(url, size) if url else None
    if thumb is None:
        ImageDraw.Draw(canvas).rounded_rectangle(
            (xy[0], xy[1], xy[0] + size[0] - 1, xy[1] + size[1] - 1), radius, fill=PLACE)
    else:
        canvas.paste(thumb, xy, round_mask(size, radius))


# ---------------------------------------------------------------- dados

def api_videos(query):
    try:
        key = Path("youtube-api-v3.key").read_text().strip()
    except OSError:
        key = ""
    if not key:
        raise ValueError("A API precisa de uma chave: crie o arquivo youtube-api-v3.key (veja o LEIA-ME).")
    params = dict(part="snippet", regionCode="BR", maxResults=24, key=key)
    endpoint = "videos"
    if query:
        endpoint = "search"
        params.update(q=query, type="video")
    else:
        params["chart"] = "mostPopular"
    response = requests.get("https://www.googleapis.com/youtube/v3/" + endpoint,
                            params=params, timeout=(4, 8))
    if response.status_code == 403:
        raise ValueError("A API recusou a consulta. Confira a chave ou a cota.")
    response.raise_for_status()
    items = []
    for entry in response.json()["items"]:
        info = entry["snippet"]
        identifier = entry["id"]["videoId"] if query else entry["id"]
        thumbs = info.get("thumbnails", {})
        items.append(dict(id=identifier, title=html.unescape(info["title"]),
                          channel=html.unescape(info["channelTitle"]),
                          thumb=thumbs.get("medium", thumbs.get("default", {})).get("url", "")))
    return items


def error_message(exc):
    if isinstance(exc, ValueError) and str(exc).startswith("A API"):
        return str(exc)
    return "Falha na consulta. Confira o Wi-Fi e aperte A para tentar de novo."


# ---------------------------------------------------------------- app

class App:
    def __init__(self):
        try:
            self.favorites = json.loads(FAVORITES.read_text())
        except (FileNotFoundError, ValueError):
            self.favorites = []
        self.tab = 0
        self.popular, self.popular_error = None, ""
        self.query, self.results, self.results_error = "", None, ""
        self.shelf = {0: 0, 1: 0, 2: 0}
        self.col = {}

    # --- conteúdo de cada aba
    def shelves(self):
        if self.tab == 0:
            rows = [("Populares no Brasil", self.popular or [])]
            rows.append(("Seus favoritos", self.favorites))
        elif self.tab == 1:
            rows = [("Resultados para “%s”" % self.query, self.results or [])] if self.query else []
        else:
            rows = [("Favoritos", self.favorites)]
        return [(title, items) for title, items in rows if items]

    def empty_message(self):
        if self.tab == 0:
            if self.popular_error:
                return "Não deu para carregar", self.popular_error
            if self.popular is None:
                return "Carregando vídeos…", ""
            return "Nada por aqui", "Nenhum vídeo popular encontrado."
        if self.tab == 1:
            if not self.query:
                return "Pesquisar no YouTube", "Aperte X para digitar o que você quer ver."
            if self.results_error:
                return "Não deu para pesquisar", self.results_error
            if self.results is None:
                return "Pesquisando…", "“%s”" % self.query
            return "Nada encontrado", "Tente outras palavras. Aperte X para pesquisar de novo."
        return "Sua biblioteca está vazia", "Aperte Y sobre um vídeo para guardá-lo aqui."

    def position(self):
        rows = self.shelves()
        if not rows:
            return rows, 0, 0
        s = max(0, min(self.shelf[self.tab], len(rows) - 1))
        self.shelf[self.tab] = s
        key = (self.tab, rows[s][0])
        c = max(0, min(self.col.get(key, 0), len(rows[s][1]) - 1))
        self.col[key] = c
        return rows, s, c

    def focused(self):
        rows, s, c = self.position()
        return rows[s][1][c] if rows else None

    def is_favorite(self, item):
        return any(v["id"] == item["id"] for v in self.favorites)

    # --- carregamento
    def ensure_loaded(self):
        if self.tab == 0 and self.popular is None and not self.popular_error:
            self.present()
            try:
                self.popular = api_videos("")
            except (requests.RequestException, KeyError, ValueError) as exc:
                self.popular_error = error_message(exc)
        if self.tab == 1 and self.query and self.results is None and not self.results_error:
            self.present()
            try:
                self.results = api_videos(self.query)
            except (requests.RequestException, KeyError, ValueError) as exc:
                self.results_error = error_message(exc)

    def retry(self):
        if self.tab == 0 and self.popular_error:
            self.popular_error = ""
            return True
        if self.tab == 1 and self.results_error:
            self.results_error = ""
            return True
        return False

    # --- desenho
    def render(self):
        image = Image.new("RGB", (W, H), BG)
        d = ImageDraw.Draw(image)
        urls = []

        # cabeçalho
        d.rounded_rectangle((MARGIN, 11, MARGIN + 30, 32), 6, fill=RED)
        d.polygon([(MARGIN + 12, 16), (MARGIN + 12, 27), (MARGIN + 21, 21.5)], fill="white")
        d.text((MARGIN + 38, 10), "YouTube", font=font(18, True), fill=TEXT)
        f = font(13)
        widths = [int(f.getlength(t)) + 22 for t in TABS]
        x = W - MARGIN - sum(widths) - 6 * (len(TABS) - 1)
        for i, (name, width) in enumerate(zip(TABS, widths)):
            active = i == self.tab
            d.rounded_rectangle((x, 12, x + width, 33), 10, fill=TEXT if active else CHIP)
            d.text((x + 11, 15), name, font=f, fill=BG if active else SUB)
            x += width + 6

        rows, s, c = self.position()
        if rows:
            item = rows[s][1][c]
            self.draw_hero(image, d, item, rows[s][0], c, len(rows[s][1]), urls)
            for slot, (title_y, cards_y) in enumerate(ROWS):
                if s + slot < len(rows):
                    title, items = rows[s + slot]
                    col = c if slot == 0 else self.col.get((self.tab, title), 0)
                    self.draw_shelf(image, d, title, items, col, slot == 0, title_y, cards_y, urls)
            if s > 0:
                d.text((W - MARGIN, ROWS[0][0] + 1), "↑ " + rows[s - 1][0], font=font(12),
                       fill=MUTED, anchor="ra")
        else:
            self.draw_empty(image, d)

        if rows and self.tab == 0 and self.popular_error:
            d.text((MARGIN, 434), ellipsize("Populares não carregaram. Troque de aba e volte para tentar de novo.",
                   font(12), W - 2 * MARGIN), font=font(12), fill=MUTED)

        # rodapé
        d.rectangle((0, FOOT_Y, W, H), fill=FOOT)
        hints = ["↕↔ Navegar", "A Assistir", "X Buscar", "Y Salvar", "L1/R1 Aba"]
        x = MARGIN
        for hint in hints:
            d.text((x, FOOT_Y + 6), hint, font=font(12), fill=MUTED)
            x += int(font(12).getlength(hint)) + 18
        d.text((W - MARGIN, FOOT_Y + 6), "B Sair", font=font(12), fill=MUTED, anchor="ra")
        return image, urls

    def draw_hero(self, image, d, item, shelf_title, index, total, urls):
        paste_thumb(image, item["thumb"], HERO_SIZE, (MARGIN, HERO_Y), 8, urls)
        x = MARGIN + HERO_SIZE[0] + 14
        width = W - MARGIN - x
        y = HERO_Y
        for line in wrap(item["title"], font(18, True), width, 3):
            d.text((x, y), line, font=font(18, True), fill=TEXT)
            y += 23
        y += 6
        d.text((x, y), ellipsize(item["channel"], font(14), width), font=font(14), fill=SUB)
        y += 20
        meta = ellipsize("%d de %d · %s" % (index + 1, total, shelf_title), font(12), width)
        d.text((x, y), meta, font=font(12), fill=MUTED)

        chips_y = HERO_Y + HERO_SIZE[1] - 24
        saved = self.is_favorite(item)
        chips = [("A  Assistir", RED, (255, 255, 255)),
                 ("Y  Remover" if saved else "Y  Salvar", CHIP, TEXT)]
        cx = x
        for text, fill, color in chips:
            w = int(font(13, True).getlength(text)) + 20
            d.rounded_rectangle((cx, chips_y, cx + w, chips_y + 24), 6, fill=fill)
            d.text((cx + 10, chips_y + 4), text, font=font(13, True), fill=color)
            cx += w + 8
        if saved:
            d.text((cx + 2, chips_y + 4), "★ Salvo", font=font(13), fill=RED)

    def draw_shelf(self, image, d, title, items, col, active, title_y, cards_y, urls):
        d.text((MARGIN, title_y), title, font=font(15, True), fill=TEXT if active else MUTED)
        start = 0 if len(items) <= 4 else max(0, min(col - 1, len(items) - 4))
        for slot, item in enumerate(items[start:start + 5]):
            x = MARGIN + slot * CARD_STEP
            paste_thumb(image, item["thumb"], CARD_SIZE, (x, cards_y), 6, urls)
            if not active:
                image.paste(BG, (x, cards_y, min(W, x + CARD_SIZE[0]), cards_y + CARD_SIZE[1]),
                            Image.new("L", CARD_SIZE, 110).crop((0, 0, min(W, x + CARD_SIZE[0]) - x, CARD_SIZE[1])))
            if self.is_favorite(item):
                d.ellipse((x + CARD_SIZE[0] - 22, cards_y + 4, x + CARD_SIZE[0] - 5, cards_y + 21), fill=(0, 0, 0))
                d.text((x + CARD_SIZE[0] - 13.5, cards_y + 12.5), "★", font=font(11), fill=RED, anchor="mm")
            if active and start + slot == col:
                d.rounded_rectangle((x - 3, cards_y - 3, x + CARD_SIZE[0] + 2, cards_y + CARD_SIZE[1] + 2),
                                    8, outline=TEXT, width=3)

    def draw_empty(self, image, d):
        title, body = self.empty_message()
        loading = title.endswith("…")
        if loading:  # esqueleto da tela enquanto carrega
            d.rounded_rectangle((MARGIN, HERO_Y, MARGIN + HERO_SIZE[0], HERO_Y + HERO_SIZE[1]), 8, fill=PLACE)
            for slot in range(5):
                x = MARGIN + slot * CARD_STEP
                d.rounded_rectangle((x, ROWS[0][1], x + CARD_SIZE[0], ROWS[0][1] + CARD_SIZE[1]), 6, fill=PLACE)
            x, width, y = MARGIN + HERO_SIZE[0] + 14, W - 2 * MARGIN - HERO_SIZE[0] - 14, HERO_Y + 4
        else:
            x, width, y = MARGIN + 24, W - 2 * MARGIN - 48, 170
        d.text((x, y), title, font=font(20, True), fill=TEXT)
        y += 32
        for line in wrap(body, font(15), width, 4):
            d.text((x, y), line, font=font(15), fill=SUB)
            y += 21

    def present(self):
        image, urls = self.render()
        display.draw_screen(image.convert("RGBA").tobytes("raw", "BGRA"))
        return urls

    def present_with_thumbs(self):
        urls = self.present()
        waiting = [f for f in (request_thumb(u) for u in urls) if f is not None]
        if waiting:
            wait(waiting, timeout=10)
            self.present()
        # adianta as miniaturas do resto das prateleiras
        for _, items in self.shelves():
            for item in items:
                request_thumb(item["thumb"])

    # --- ações
    def toggle_favorite(self):
        item = self.focused()
        if not item:
            return
        remaining = [v for v in self.favorites if v["id"] != item["id"]]
        if len(remaining) == len(self.favorites):
            remaining.insert(0, item)
        temp = FAVORITES.with_suffix(".tmp")
        temp.write_text(json.dumps(remaining, ensure_ascii=False))
        temp.replace(FAVORITES)
        self.favorites = remaining

    def search(self):
        kb.reset_buffer()
        term = kb.text_input(self.query)
        if term and term.strip():
            self.query, self.results, self.results_error = term.strip(), None, ""
            self.shelf[1] = 0
            self.col = {k: v for k, v in self.col.items() if k[0] != 1}
        self.tab = 1

    def handle(self, button, value):
        """Devolve False quando o app deve fechar."""
        rows, s, c = self.position()
        if button in ("B", "MENU"):
            return False
        if button == "DY" and rows:
            self.shelf[self.tab] = max(0, min(s - value, len(rows) - 1))
        elif button == "DX" and rows:
            key = (self.tab, rows[s][0])
            self.col[key] = max(0, min(c + value, len(rows[s][1]) - 1))
        elif button in ("L1", "R1"):
            self.tab = (self.tab + (1 if button == "R1" else -1)) % len(TABS)
            self.retry()  # se a aba tinha dado erro, tenta de novo ao voltar nela
        elif button == "X":
            self.search()
        elif button == "Y":
            self.toggle_favorite()
        elif button == "A":
            item = self.focused()
            if item:
                if not play_video("https://www.youtube.com/watch?v=" + item["id"]):
                    return False
                display.reset_screen()
            else:
                self.retry()
        return True

    def run(self):
        while True:
            self.ensure_loaded()
            self.present_with_thumbs()
            while True:
                button, value = buttoninput.take_input().split()
                value = int(value)
                if value and button in ("A", "B", "MENU", "X", "Y", "DX", "DY", "L1", "R1"):
                    break
            if not self.handle(button, value):
                return


def main():
    App().run()


if __name__ == "__main__":
    main()
