#!/usr/bin/env bash
# Build the macOS .app bundle for Centaur-superdoor.
#
# Output: dist/Centaur-superdoor-darwin-arm64/Centaur-superdoor.app
# Run from the repo root.

set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_DIR"

echo "==> Generating icon"
/opt/homebrew/bin/python3.11 scripts/generate-icon.py 2>/dev/null \
  || python3 scripts/generate-icon.py

echo "==> Installing dependencies (if needed)"
[[ -d node_modules/electron/dist ]] || {
  npm install
  (cd node_modules/electron && node install.js)
}

echo "==> Packaging"
npx --yes @electron/packager . Centaur-superdoor \
  --platform=darwin --arch=arm64 \
  --icon=assets/icon.icns \
  --app-bundle-id=com.centaur.superdoor \
  --app-version=1.0.0 \
  --overwrite --out=dist \
  --ignore='^/node_modules' \
  --ignore='^/\.git' \
  --ignore='^/dist'

APP="dist/Centaur-superdoor-darwin-arm64/Centaur-superdoor.app"

# @electron/packager occasionally fails to swap the app icon; apply it
# deterministically (the bundle's CFBundleIconFile is "electron.icns").
echo "==> Applying icon"
cp assets/icon.icns "$APP/Contents/Resources/electron.icns"

echo "==> Ad-hoc signing (so Gatekeeper does not flag the local build)"
codesign --force --deep --sign - "$APP"

echo ""
echo "==> Done: $REPO_DIR/$APP"
