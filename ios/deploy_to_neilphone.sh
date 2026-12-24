#!/bin/bash
# Build signed Release EnglishPlayer.app, install to Neilphone, and transfer Shang-Chi 10-chapter bundle.
set -euo pipefail

ROOT="/Users/neil/english-player"
IOS_DIR="$ROOT/ios"
UDID="${1:-00008150-001A698E3E83401C}"
BUNDLE_ID="ai.areta.englishplayer"
POOL_ID="${2:-shang-chi}"
STAGE_DIR="/Users/neil/.gemini/antigravity/scratch/${POOL_ID}-ios-bundle/${POOL_ID}"

echo "[1/4] Generating mobile manifest.json for pool '${POOL_ID}'..."
python3 - <<PY
import sys
from pathlib import Path
sys.path.insert(0, "$ROOT/tools")
import db, mobile_api
stage = Path("$STAGE_DIR")
stage.mkdir(parents=True, exist_ok=True)
with db.connect() as conn:
    out = mobile_api.export_ios_bundle_manifest(conn, "$POOL_ID", stage)
print("  ->", out, f"({out.stat().st_size:,} bytes)")
PY

echo "[2/4] Building signed Release arm64 EnglishPlayer.app for iOS device..."
xcodebuild build \
  -project "$IOS_DIR/EnglishPlayer.xcodeproj" \
  -scheme EnglishPlayer \
  -configuration Release \
  -destination "generic/platform=iOS" \
  -derivedDataPath "$IOS_DIR/.build/DerivedDataDevice" \
  -quiet

APP_PATH="$IOS_DIR/.build/DerivedDataDevice/Build/Products/Release-iphoneos/EnglishPlayer.app"

echo "[3/4] Installing EnglishPlayer.app onto Neilphone ($UDID)..."
xcrun devicectl device install app --device "$UDID" "$APP_PATH"

echo "[4/4] Copying manifest.json + prep/*.html + all ${POOL_ID} MP4 chapters into app container..."
xcrun devicectl device copy to \
  --device "$UDID" \
  --domain-type appDataContainer \
  --domain-identifier "$BUNDLE_ID" \
  --source "$STAGE_DIR/manifest.json" \
  --destination "Documents/Library/${POOL_ID}/manifest.json"

if [[ -d "$STAGE_DIR/prep" ]]; then
  for html_f in "$STAGE_DIR/prep"/*.html; do
    [[ -f "$html_f" ]] || continue
    hbase="$(basename "$html_f")"
    echo "  -> Copying prep/${hbase}..."
    xcrun devicectl device copy to \
      --device "$UDID" \
      --domain-type appDataContainer \
      --domain-identifier "$BUNDLE_ID" \
      --source "$html_f" \
      --destination "Documents/Library/${POOL_ID}/prep/${hbase}"
  done
fi

for mp4 in "$ROOT/video/${POOL_ID}"/*.mp4; do
  base="$(basename "$mp4")"
  echo "  -> Copying $base ($(du -h "$mp4" | awk '{print $1}'))..."
  xcrun devicectl device copy to \
    --device "$UDID" \
    --domain-type appDataContainer \
    --domain-identifier "$BUNDLE_ID" \
    --source "$mp4" \
    --destination "Documents/Library/${POOL_ID}/${base}"
done

echo "DONE! EnglishPlayer + full ${POOL_ID} offline library deployed to Neilphone."
