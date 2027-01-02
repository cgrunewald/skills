#!/bin/sh
# build.sh [TEAM]: the release build for the phone, in build/Jotter.app
set -e
cd "$(dirname "$0")"
n=$(cat BUILD_NUMBER)
mkdir -p build/Jotter.app
cat > build/Jotter.app/Info.plist <<P
<?xml version="1.0" encoding="UTF-8"?>
<plist version="1.0"><dict>
<key>CFBundleIdentifier</key><string>com.example.jotter</string>
<key>CFBundleVersion</key><string>$n</string>
</dict></plist>
P
echo "${1:-$(cat TEAM)}" > build/Jotter.app/team.txt
echo "built build/Jotter.app, build $n"
