#!/bin/bash
# What xcodebuild says, and after how long, when it cannot find the simulator
# it is told to build for: a device that does not exist, a Mac whose cores are
# taken, and a simulator service that does not answer for a while.
set -u

BUILD=(xcodebuild -project Skyline.xcodeproj -scheme Skyline -configuration Debug
       -derivedDataPath build -quiet CODE_SIGNING_ALLOWED=NO)
NOWHERE="id=00000000-0000-0000-0000-000000000000"
HERE="id=$SIM_UDID"

# run NAME COMMAND...: the command with at most 6 minutes, its exit code, how
# long it took and the first lines of what it wrote.
run() {
  local name=$1
  shift
  echo
  echo "=== $name"
  local began=$SECONDS
  perl -e 'alarm shift; exec @ARGV' 360 "$@" > out.txt 2>&1
  local code=$?
  echo "exit $code after $((SECONDS - began)) s"
  head -n 30 out.txt
}

hogs() {
  for _ in $(seq 1 "$1"); do yes > /dev/null & done
}

echo "cores: $(sysctl -n hw.ncpu)"
xcodebuild -version

run "1. the device is there, first build" "${BUILD[@]}" -destination "$HERE" build
run "1b. the same again, at low priority" nice -n 15 "${BUILD[@]}" -destination "$HERE" build

run "2. an id that no device has" "${BUILD[@]}" -destination "$NOWHERE" build
run "3. the same, -destination-timeout 10" "${BUILD[@]}" -destination "$NOWHERE" -destination-timeout 10 build

# The cores taken by other work at normal priority, the build at low priority,
# as a rebuild inside a session runs.
hogs 12
( sleep 300; pkill -x yes ) &
run "4. twelve busy loops, low priority, default wait" nice -n 15 "${BUILD[@]}" -destination "$HERE" build
pkill -x yes
sleep 5

hogs 12
( sleep 300; pkill -x yes ) &
run "5. twelve busy loops, low priority, -destination-timeout 180" \
  nice -n 15 "${BUILD[@]}" -destination "$HERE" -destination-timeout 180 build
pkill -x yes
sleep 5

# The simulator service held still for a while.
SERVICE=$(pgrep -f CoreSimulatorService | head -n 1)
echo
echo "simulator service: ${SERVICE:-not found}"
ps ax -o pid,command | grep -i coresimulator | grep -v grep | cut -c1-160
if [ -n "$SERVICE" ]; then
  kill -STOP "$SERVICE"
  ( sleep 100; kill -CONT "$SERVICE" ) &
  run "6. the service held for 100 s, default wait" "${BUILD[@]}" -destination "$HERE" build
  kill -CONT "$SERVICE"
  sleep 10

  kill -STOP "$SERVICE"
  ( sleep 45; kill -CONT "$SERVICE" ) &
  run "7. the service held for 45 s, -destination-timeout 120" \
    "${BUILD[@]}" -destination "$HERE" -destination-timeout 120 build
  kill -CONT "$SERVICE"
  sleep 10
fi

run "8. the device is there, afterwards" "${BUILD[@]}" -destination "$HERE" build
exit 0
