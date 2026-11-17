#!/bin/bash
# Render sirasinda sistem kaynak kullanimini olcer. Cikti: measure_*.log
cd "$(dirname "$0")/.."
vmstat 5 > measure_vmstat.log &  V=$!
P=$(pgrep -x -o gnome-shell)
( while true; do top -b -d 5 -n 2 -p $P | awk '$1==p{print $9}' p=$P | tail -1; done ) > measure_shell.log &  T=$!
/usr/bin/time -v nice -n 10 bash tools/render_all.sh > render_all.log 2> measure_time.log
kill $V $T 2>/dev/null
echo MEASURE_DONE >> render_all.log
