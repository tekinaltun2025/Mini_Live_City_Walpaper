#!/bin/bash
# gnome-shell CPU maliyeti: eklenti açık/kapalı dönüşümlü ölçülür (A/B/A/B...), değer = bir çekirdeğin yüzdesi.
P=$(pgrep -x -o gnome-shell); W=${1:-20}; N=${2:-3}; HZ=$(getconf CLK_TCK)
cpu(){ awk '{print $14+$15}' /proc/$P/stat; }
meas(){ a=$(cpu); sleep $W; b=$(cpu); echo "scale=1; ($b-$a)*100/$HZ/$W" | bc; }
on=(); off=()
for i in $(seq $N); do
  gnome-extensions enable minicity@tekinaltun; sleep 8; on+=($(meas))
  gnome-extensions disable minicity@tekinaltun; sleep 4; off+=($(meas))
done
gnome-extensions enable minicity@tekinaltun
echo "ACIK : ${on[*]}"; echo "KAPALI: ${off[*]}"
echo "${on[*]}" | tr ' ' '\n' | awk '{s+=$1}END{printf "acik ort %.1f\n",s/NR}'
echo "${off[*]}" | tr ' ' '\n' | awk '{s+=$1}END{printf "kapali ort %.1f\n",s/NR}'
