#!/usr/bin/env bash
# Installs a native macOS Finder Quick Action ("Strip EXIF & GPS (exifclean)")
# Copyright (c) 2026 Treegarden Software Ltd (MIT License)
set -euo pipefail

OPEN_VAULTRON=0
if [[ "${1:-}" == "--open-vaultron" ]]; then
  OPEN_VAULTRON=1
fi

EXIFCLEAN_BIN="$(command -v exifclean || true)"
if [[ -z "$EXIFCLEAN_BIN" ]]; then
  SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
  if [[ -f "$SCRIPT_DIR/exifclean.py" ]]; then
    EXIFCLEAN_BIN="/usr/bin/env python3 \"$SCRIPT_DIR/exifclean.py\""
  else
    echo "Error: exifclean not found on PATH. Install via Homebrew (brew tap trgsoft/tap && brew install exifclean) or run from the repo directory." >&2
    exit 1
  fi
fi

if [[ "$OPEN_VAULTRON" -eq 1 ]]; then
  WORKFLOW_NAME="Strip EXIF &amp; Open Vaultron"
  WORKFLOW_DIR="$HOME/Library/Services/Strip EXIF & Open Vaultron.workflow"
  EXTRA_CMD='open -a Vaultron 2>/dev/null || true'
else
  WORKFLOW_NAME="Strip EXIF &amp; GPS (exifclean)"
  WORKFLOW_DIR="$HOME/Library/Services/Strip EXIF & GPS (exifclean).workflow"
  EXTRA_CMD=''
fi

mkdir -p "$WORKFLOW_DIR/Contents"

cat > "$WORKFLOW_DIR/Contents/Info.plist" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>NSServices</key>
  <array>
    <dict>
      <key>NSMenuItem</key>
      <dict>
        <key>default</key>
        <string>${WORKFLOW_NAME}</string>
      </dict>
      <key>NSMessage</key>
      <string>runWorkflowAsService</string>
      <key>NSSendFileTypes</key>
      <array>
        <string>public.jpeg</string>
        <string>public.png</string>
        <string>org.webmproject.webp</string>
      </array>
    </dict>
  </array>
</dict>
</plist>
EOF

cat > "$WORKFLOW_DIR/Contents/document.wflow" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>AMApplicationBuild</key>
  <string>523</string>
  <key>AMApplicationVersion</key>
  <string>2.10</string>
  <key>AMDocumentVersion</key>
  <string>2</string>
  <key>actions</key>
  <array>
    <dict>
      <key>action</key>
      <dict>
        <key>AMAccepts</key>
        <dict>
          <key>Container</key>
          <string>List</string>
          <key>Optional</key>
          <true/>
          <key>Types</key>
          <array>
            <string>com.apple.cocoa.string</string>
          </array>
        </dict>
        <key>AMActionVersion</key>
        <string>2.0.3</string>
        <key>AMApplication</key>
        <array>
          <string>Automator</string>
        </array>
        <key>AMParameterProperties</key>
        <dict>
          <key>COMMAND_STRING</key>
          <dict/>
          <key>CheckedForUserDefaultShell</key>
          <dict/>
          <key>inputMethod</key>
          <dict/>
          <key>shell</key>
          <dict/>
          <key>source</key>
          <dict/>
        </dict>
        <key>AMProvides</key>
        <dict>
          <key>Container</key>
          <string>List</string>
          <key>Types</key>
          <array>
            <string>com.apple.cocoa.string</string>
          </array>
        </dict>
        <key>ActionBundlePath</key>
        <string>/System/Library/Automator/Run Shell Script.action</string>
        <key>ActionName</key>
        <string>Run Shell Script</string>
        <key>ActionParameters</key>
        <dict>
          <key>COMMAND_STRING</key>
          <string>export PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"
for f in "\$@"; do
  ${EXIFCLEAN_BIN} --in-place "\$f"
done
${EXTRA_CMD}</string>
          <key>CheckedForUserDefaultShell</key>
          <true/>
          <key>inputMethod</key>
          <integer>1</integer>
          <key>shell</key>
          <string>/bin/bash</string>
          <key>source</key>
          <string></string>
        </dict>
        <key>BundleIdentifier</key>
        <string>com.apple.RunShellScript</string>
        <key>CFBundleVersion</key>
        <string>2.0.3</string>
      </dict>
    </dict>
  </array>
  <key>workflowMetaData</key>
  <dict>
    <key>applicationBundleIDsByPath</key>
    <dict/>
    <key>applicationPaths</key>
    <array/>
    <key>inputTypeIdentifier</key>
    <string>com.apple.Automator.fileSystemObject.image</string>
    <key>outputTypeIdentifier</key>
    <string>com.apple.Automator.nothing</string>
    <key>presentationMode</key>
    <integer>15</integer>
    <key>processesInput</key>
    <integer>0</integer>
    <key>serviceInputTypeIdentifier</key>
    <string>com.apple.Automator.fileSystemObject.image</string>
    <key>serviceOutputTypeIdentifier</key>
    <string>com.apple.Automator.nothing</string>
    <key>workflowTypeIdentifier</key>
    <string>com.apple.Automator.servicesMenu</string>
  </dict>
</dict>
</plist>
EOF

echo "Installed Finder Quick Action: $WORKFLOW_DIR"
echo "Right-click any JPEG, PNG, or WebP in Finder -> Quick Actions to run it."
