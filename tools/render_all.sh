#!/bin/bash
# Tüm hava durumları x 6 saat dilimi (+ rüzgâr için ağaç katmanları). Kullanım: render_all.sh [hava listesi]
cd "$(dirname "$0")/.."
B=$HOME/.local/opt/blender-5.0.1-linux-x64/blender
LIST=${1:-"clear cloudy rain snow wind"}
$B -b -P tools/render.py -- mask 24 noon clear >/dev/null 2>&1
for w in $LIST; do
  if [ $w = clear ]; then S=96; T=""; else S=64; T="${w}_"; fi
  M=occ_mask.png
  if [ $w = wind ]; then $B -b -P tools/render.py -- mask 24 noon wind >/dev/null 2>&1; M=occ_mask_wind.png; fi
  for ph in noon night sunrise morning afternoon sunset; do
    $B -b -P tools/render.py -- full $S $ph $w >/dev/null 2>&1
    magick city_$T$ph.png \( $M -alpha extract \) -compose CopyOpacity -composite occ_$T$ph.png
    if [ $w = wind ]; then for k in 0 1 2; do $B -b -P tools/render.py -- trees 48 $ph wind $k >/dev/null 2>&1; done; fi
    echo "done $w $ph $(date +%H:%M:%S)"
  done
  [ $w = clear ] && cp city_noon.png city.png
done
echo ALL_DONE
