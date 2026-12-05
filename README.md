# Anbernic Stock Apps

Apps para o **sistema original de fábrica** dos portáteis Anbernic com chip H700
(RG40XX H, RG40XX V, RG35XX Plus/H/SP, RG CubeXX…). Não é preciso trocar o sistema
nem instalar nada: basta copiar uma pasta para o cartão.

> **Beta.** Testado em um RG40XX H e um RG35XX Plus com o sistema original
> (com o Stock OS Modification), incluindo partida pela **rede direta com o
> roteador desligado**. Relatos de outros modelos são bem-vindos nas *Issues*.

*English summary at the end.*

---

## 🎮 Jogar Junto — multiplayer em rede

Dois consoles na mesma rede se encontram sozinhos. Um cria a sala escolhendo o
jogo; o outro vê a sala aparecer e entra com **A**. O app abre o RetroArch
(netplay) ou o PPSSPP (ad hoc) já configurados.

| Lista de consoles | Escolha do jogo | Rede direta |
|---|---|---|
| ![](docs/jogar-junto-lista.png) | ![](docs/jogar-junto-jogos.png) | ![](docs/jogar-junto-rede-direta.png) |

- **Salas automáticas**: sem digitar IP, sem mexer no menu do RetroArch.
- **Confere a ROM**: avisa se o arquivo do jogo for diferente nos dois consoles.
- **Rede direta (sem roteador)**: um console cria um Wi-Fi próprio e o outro
  conecta. Funciona no carro, na viagem, em qualquer lugar. O Wi-Fi de casa
  continua ligado.
- **Sistemas**: Super Nintendo, Mega Drive, NES, Arcade (FBNeo, CPS1/2/3,
  Neo Geo, MAME 2003+), Master System, PC Engine, PlayStation (experimental) e
  PSP (ad hoc, experimental).

**Controles:** ↕ escolher · **A** entrar na sala · **X** criar sala ·
**Y** rede direta · **B** voltar/sair

**Importante:** os dois consoles precisam ter o **mesmo arquivo** do jogo, na
mesma pasta de sistema (por exemplo `Roms/SFC`).

## 📺 YouTube-TV — YouTube no estilo TV

Interface pensada para a tela de 4" e só os botões: destaque do vídeo em foco,
prateleiras horizontais, busca e favoritos. Baseado no **Z3yt**
e tocado pelo `mpv` + `yt-dlp`.

![](docs/youtube-tv-inicio.png)

**Controles:** ↕ prateleira · ←→ vídeos · **A** assistir · **X** buscar ·
**Y** favoritar · **L1/R1** abas · **B** sair

**Chave da API (obrigatória):** a lista de vídeos usa a YouTube Data API v3.
Crie uma chave gratuita no [Google Cloud Console](https://console.cloud.google.com/apis/library/youtube.googleapis.com)
e salve só a chave, em uma linha, no arquivo
`Roms/APPS/YouTube-RG40-dados/Z3yt/youtube-api-v3.key`.

---

## Instalação

1. Baixe os ZIPs:
   - **[Jogar-Junto-v3.zip](https://github.com/jerson1000/anbernic-stock-apps/raw/main/downloads/Jogar-Junto-v3.zip)**
   - **[YouTube-TV-v2.zip](https://github.com/jerson1000/anbernic-stock-apps/raw/main/downloads/YouTube-TV-v2.zip)** (já inclui o yt-dlp)
2. Extraia **no computador** (extrair direto no cartão pode falhar).
3. Copie a pasta `APPS` para a pasta `Roms` do cartão, juntando com a que já existe.
4. No console: **Central de Aplicações → APPS**.

Os ícones já vão junto, em `Roms/APPS/Imgs/`.

![](docs/icones.png)

## Problemas

Cada app grava um registro em `Roms/APPS/`:
`Jogar-Junto-log.txt` e `YouTube-TV-log.txt`. Abra uma *Issue* com o arquivo.

## Créditos e licença

- Licença **GPL-3.0** (ver [LICENSE](LICENSE)).
- YouTube-TV e partes da tela do Jogar Junto derivam do
  **Z3yt** (GPL-3.0).
- Fonte [Inter](https://rsms.me/inter) e JetBrains Mono sob a SIL Open Font License.
- [yt-dlp](https://github.com/yt-dlp/yt-dlp) (Unlicense), incluído no ZIP do YouTube-TV.
- Feito por [jerson1000](https://github.com/jerson1000) com a ajuda do Claude (Anthropic).

Este projeto não tem relação com a Anbernic, o Google ou o YouTube.

---

## English summary

Apps for the **stock firmware** of Anbernic H700 handhelds (RG40XX H/V, RG35XX…).
No custom firmware needed: just copy a folder to the SD card.

- **Jogar Junto** ("Play Together"): local multiplayer with automatic lobby.
  One console hosts a room, the other joins with A. Launches RetroArch netplay
  or PPSSPP ad hoc preconfigured. Includes a **direct Wi-Fi mode** (no router):
  one console creates its own network on `wlan1` while staying on home Wi-Fi.
- **YouTube-TV**: TV-style YouTube for the 4" screen (hero + shelves, search,
  favorites). Based on Z3yt. Requires your own free YouTube Data API v3 key in
  `Roms/APPS/YouTube-RG40-dados/Z3yt/youtube-api-v3.key`.

Install: download the ZIPs from the `downloads` folder, extract on a computer, copy `APPS`
into `Roms` on the SD card. License: GPL-3.0.
