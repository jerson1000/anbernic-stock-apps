#!/bin/sh
# Jogar Junto - multiplayer em rede local (RG40XX H, sistema original)
base=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
log="$base/Jogar-Junto-log.txt"
: >"$log"
exec >>"$log" 2>&1
date
cd "$base/Jogar-Junto-dados" || exit 1
python3 jogarjunto.py
