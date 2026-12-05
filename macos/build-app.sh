#!/bin/zsh
# Build "Local AI.app", a double-clickable launcher for this repository.
#   macos/build-app.sh                   → ~/Applications/Local AI.app
#   macos/build-app.sh ~/Desktop         → ~/Desktop/Local AI.app
set -euo pipefail
REPO="${0:A:h:h}"
DEST="${1:-$HOME/Applications}"
PY="${PYTHON:-/opt/homebrew/bin/python3}"
APP="$DEST/Local AI.app"
"$PY" -c 'import sys; assert sys.version_info >= (3, 11), "Python 3.11+ needed"'
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
cat > "$APP/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleName</key><string>Local AI</string>
  <key>CFBundleDisplayName</key><string>Local AI</string>
  <key>CFBundleIdentifier</key><string>local.localai.launcher</string>
  <key>CFBundleExecutable</key><string>LocalAI</string>
  <key>CFBundleIconFile</key><string>AppIcon</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>1.0</string>
  <key>LSUIElement</key><true/>
</dict></plist>
PLIST
cat > "$APP/Contents/MacOS/LocalAI" <<LAUNCHER
#!/bin/zsh
# Local AI launcher: start the supervisor if needed, then open the chat.
exec "$PY" "$REPO/localai/ctl.py" open
LAUNCHER
chmod +x "$APP/Contents/MacOS/LocalAI"
cp "$REPO/macos/AppIcon.icns" "$APP/Contents/Resources/AppIcon.icns"
echo "Built $APP"
