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
SERVICE=$(pgrep -f CoreSimulatorService | head -n 1)
echo "simulator service: ${SERVICE:-not found}"
# The first run showed: with the service held, the default wait ends after
# 61 s with "Unable to find a device". Is a longer wait kept to?
kill -STOP "$SERVICE"
( sleep 90; kill -CONT "$SERVICE" ) &
run "9. the service held for 90 s, low priority, -destination-timeout 120"   nice -n 15 "${BUILD[@]}" -destination "$HERE" -destination-timeout 120 build
kill -CONT "$SERVICE"
sleep 15

kill -STOP "$SERVICE"
( sleep 150; kill -CONT "$SERVICE" ) &
run "10. the service held for 150 s, -destination-timeout 120"   "${BUILD[@]}" -destination "$HERE" -destination-timeout 120 build
kill -CONT "$SERVICE"
sleep 45

run "8. the device is there, afterwards" "${BUILD[@]}" -destination "$HERE" build
exit 0
