#!/bin/sh
set -eu
base=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
exec >"$base/YouTube-TV-log.txt" 2>&1
date -u
app="$base/YouTube-RG40-dados"
cd "$app/Z3yt"
python3 -c "import display; display.draw_text('Abrindo YouTube...')" || true
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
bin="$app/bin/yt-dlp_linux_aarch64"
# Some stock firmware mounts the ROM partition without execute permissions.
cp "$bin" "$work/yt-dlp"
chmod 755 "$work/yt-dlp"
ln -s yt-dlp "$work/youtube-dl"
export PATH="$work:$PATH"
yt-dlp --version
python3 console_tv.py
