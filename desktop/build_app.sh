#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
APP_NAME="English Player"
BUILD_DIR="$SCRIPT_DIR/build"
APP_BUNDLE="$BUILD_DIR/${APP_NAME}.app"
INSTALL_PATH="/Applications/${APP_NAME}.app"

rm -rf "$BUILD_DIR"
mkdir -p "$APP_BUNDLE/Contents/MacOS" "$APP_BUNDLE/Contents/Resources"

echo "[1/4] Generating AppIcon.icns..."
ICON_PNG="$BUILD_DIR/icon_1024.png"
ICONSET="$BUILD_DIR/AppIcon.iconset"
mkdir -p "$ICONSET"

SHARED_ICON="$PROJECT_ROOT/ios/EnglishPlayer/Assets.xcassets/AppIcon.appiconset/AppIcon-1024.png"
if [ -f "$SHARED_ICON" ]; then
  cp "$SHARED_ICON" "$ICON_PNG"
else
  swift "$SCRIPT_DIR/make_icon.swift" "$ICON_PNG"
fi

for sz in 16 32 128 256 512; do
  sips -z "$sz" "$sz" "$ICON_PNG" --out "$ICONSET/icon_${sz}x${sz}.png" >/dev/null
  sz2=$((sz * 2))
  sips -z "$sz2" "$sz2" "$ICON_PNG" --out "$ICONSET/icon_${sz}x${sz}@2x.png" >/dev/null
done
iconutil -c icns "$ICONSET" -o "$APP_BUNDLE/Contents/Resources/AppIcon.icns"

echo "[2/4] Writing Info.plist..."
cat > "$APP_BUNDLE/Contents/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key>
  <string>English Player</string>
  <key>CFBundleDisplayName</key>
  <string>English Player</string>
  <key>CFBundleIdentifier</key>
  <string>com.english-player.desktop</string>
  <key>CFBundleVersion</key>
  <string>2.0.0</string>
  <key>CFBundleShortVersionString</key>
  <string>2.0.0</string>
  <key>CFBundlePackageType</key>
  <string>APPL</string>
  <key>CFBundleExecutable</key>
  <string>EnglishPlayer</string>
  <key>CFBundleIconFile</key>
  <string>AppIcon</string>
  <key>LSMinimumSystemVersion</key>
  <string>14.0</string>
  <key>NSHighResolutionCapable</key>
  <true/>
  <key>NSMicrophoneUsageDescription</key>
  <string>用于在「今日开口」中录制你的英语跟读，并与原片演员原声自动对比。</string>
</dict>
</plist>
PLIST

echo "[3/4] Compiling pure-Swift native macOS arm64 binary (zero local server)..."
swiftc -O -parse-as-library \
  -target arm64-apple-macosx14.0 \
  -framework AppKit \
  -framework SwiftUI \
  -framework AVFoundation \
  -framework CoreMedia \
  -framework MediaPlayer \
  -framework MediaToolbox \
  -framework Network \
  -framework WebKit \
  "$PROJECT_ROOT/ios/EnglishPlayer/Models/Models.swift" \
  "$PROJECT_ROOT/ios/EnglishPlayer/Engine/SentenceEngine.swift" \
  "$PROJECT_ROOT/ios/EnglishPlayer/Engine/ProgressiveUnlockEngine.swift" \
  "$PROJECT_ROOT/ios/EnglishPlayer/Engine/RecommenderEngine.swift" \
  "$PROJECT_ROOT/ios/EnglishPlayer/Engine/AudioEnhancer.swift" \
  "$SCRIPT_DIR/MacNotchIsland.swift" \
  "$SCRIPT_DIR/MacLANSyncServer.swift" \
  "$SCRIPT_DIR/MacLibraryStore.swift" \
  "$SCRIPT_DIR/MacPlayerController.swift" \
  "$SCRIPT_DIR/MacSpeakingView.swift" \
  "$SCRIPT_DIR/MacThemeAndViews.swift" \
  "$SCRIPT_DIR/EnglishPlayerApp.swift" \
  -o "$APP_BUNDLE/Contents/MacOS/EnglishPlayer"

# Ad-hoc codesign so macOS Gatekeeper treats the bundle cleanly
codesign --force --deep --sign - "$APP_BUNDLE" >/dev/null 2>&1 || true

echo "[4/4] Installing to $INSTALL_PATH..."
SHOULD_RELAUNCH=0
if pgrep -x EnglishPlayer >/dev/null 2>&1 || pgrep -f "english-player/tools/player.lua" >/dev/null 2>&1; then
  SHOULD_RELAUNCH=1
fi
killall EnglishPlayer >/dev/null 2>&1 || true
sleep 0.6
rm -rf "$INSTALL_PATH"
cp -R "$APP_BUNDLE" "$INSTALL_PATH"

if [ "$SHOULD_RELAUNCH" -eq 1 ]; then
  echo "[5/5] Relaunching English Player in background to reattach active mpv & Notch bar..."
  open -a "$INSTALL_PATH" || true
fi

echo "Built and installed pure native macOS app: $INSTALL_PATH"
