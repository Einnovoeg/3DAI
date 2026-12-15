#!/bin/zsh
# Build the native 3DAI app. Run from anywhere.
set -euo pipefail
cd "$(dirname "$0")"

if ! command -v xcodegen >/dev/null 2>&1; then
  echo "xcodegen is required: brew install xcodegen" >&2
  exit 1
fi

xcodegen generate
xcodebuild \
  -project ThreeDAI.xcodeproj \
  -scheme ThreeDAI \
  -configuration Release \
  -derivedDataPath build \
  build

APP="build/Build/Products/Release/3DAI.app"
if [[ ! -d "$APP" ]]; then
  echo "Build finished but $APP is missing." >&2
  exit 1
fi
echo
echo "Built $APP"
echo "Open it with: open \"$APP\""
