#!/bin/bash
# Tüm hava durumları x 6 saat dilimi (+ rüzgâr için ağaç katmanları, gündüz gölge maskeleri). Kullanım: render_all.sh [hava listesi]
# MC_DIR: girdi (scene.json, city.json) ve çıktı klasörü (yoksa eklenti klasörü). BLENDER: blender yolu.
set -e
T0=$(cd "$(dirname "$0")" && pwd)
export MC_DIR=$(realpath -m "${MC_DIR:-$T0/..}")
BL=${BLENDER:-$HOME/.local/opt/blender-5.0.1-linux-x64/blender}
LOG=$MC_DIR/blender.log
cd "$MC_DIR"
for f in scene.json city.json; do [ -f $f ] || { echo "HATA: $MC_DIR/$f yok" >&2; exit 1; }; done
trap 'echo "HATA: $w $ph satır $LINENO: $BASH_COMMAND (günlük: $LOG)" >&2' ERR
set -E
: > "$LOG"
B() { echo "\$ blender $*" >>"$LOG"; "$BL" -b --python-exit-code 1 -P "$T0/render.py" -- "$@" >>"$LOG" 2>&1 || { echo "HATA: blender $* (günlük: $LOG)" >&2; exit 1; }; }
FAIR=$(grep -c '"k":"fair"' scene.json || true)   # lunapark yoksa çark karesi de yok
LIST=${1:-"clear cloudy rain snow wind"}
B mask 24 noon clear
for w in $LIST; do
  if [ $w = clear ]; then S=96; T=""; else S=64; T="${w}_"; fi
  M=occ_mask.png
  if [ $w = wind ]; then B mask 24 noon wind; M=occ_mask_wind.png; fi
  for ph in noon night sunrise morning afternoon sunset; do
    B full $S $ph $w
    magick city_$T$ph.png \( $M -alpha extract \) -compose CopyOpacity -composite occ_$T$ph.png
    if [ $w = wind ]; then for k in 0 1 2; do B trees 48 $ph wind $k; done; fi
    echo "done $w $ph $(date +%H:%M:%S)"
  done
  if [ $w = clear ]; then
    cp city_noon.png city.png
    for ph in sunrise morning noon afternoon sunset; do python3 "$T0/golge.py" city_$ph.png occ_mask.png golge_$ph.png; done
    if [ $FAIR != 0 ]; then for ph in noon night sunrise morning afternoon sunset; do B wheel 48 $ph clear; done; fi
  fi
  if [ $w = cloudy ] && [ $FAIR != 0 ]; then B wheel 48 noon cloudy; fi
done
echo ALL_DONE
