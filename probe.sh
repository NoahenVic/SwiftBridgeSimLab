#!/bin/bash
# How busy the Mac is after the simulator's window is open, and whether the
# first time the screen's list is asked for is what makes it busy.
#
#   probe.sh <seconds after which the list is first asked for>
set -u
FIRST_LIST=$1
HELPER="$RUNNER_TEMP/sim_screen"
read -r _ X Y WIDTH HEIGHT _ _ <<< "$("$HELPER" window)"
AREA="$X,$Y,$WIDTH,$HEIGHT"
echo "cores: $(sysctl -n hw.ncpu); window $AREA; the list is first asked for after $FIRST_LIST s"

now() { perl -MTime::HiRes=time -e 'printf "%.1f", time'; }
since() { perl -MTime::HiRes=time -e "printf '%.1f', time - $1"; }

BEGAN=$SECONDS
while [ $(( SECONDS - BEGAN )) -lt 540 ]; do
  AT=$(( SECONDS - BEGAN ))
  LOAD=$(sysctl -n vm.loadavg | awk '{print $2}')
  T=$(now)
  perl -e 'alarm 30; exec @ARGV' screencapture -x -R "$AREA" -t jpg "$RUNNER_TEMP/probe.jpg" > /dev/null 2>&1
  PICTURE="$(since "$T") s (exit $?)"
  LIST="-"
  if [ "$AT" -ge "$FIRST_LIST" ]; then
    T=$(now)
    COUNT=$(perl -e 'alarm 40; exec @ARGV' "$HELPER" elements 2> /dev/null \
      | python3 -c 'import json, sys; print(len(json.load(sys.stdin)["elements"]))' 2> /dev/null)
    LIST="$(since "$T") s, ${COUNT:-none} listed"
  fi
  TOP=$(ps -Aro pcpu,comm | sed 1d | head -n 5 | awk '{c=$1; $1=""; n=split($0,a,"/"); printf "%s %s; ", c, a[n]}')
  echo "t=${AT}s load $LOAD | picture $PICTURE | list $LIST | $TOP"
  sleep 8
done
exit 0
