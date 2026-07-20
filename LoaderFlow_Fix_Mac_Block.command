#!/bin/bash

# Clear screen
clear

echo "=========================================================="
echo "          LoaderFlow macOS Gatekeeper Fix"
echo "=========================================================="
echo "This script will remove the Apple quarantine flag from"
echo "LoaderFlow.app so that you can open it normally without"
echo "the 'App is damaged' or 'Cannot be opened' error."
echo ""

# Get the directory where this script is located
DIR="$( cd "$( dirname "${BASH_SOURCE[0]}" )" && pwd )"
APP_PATH="$DIR/LoaderFlow.app"

if [ -d "$APP_PATH" ] && [ -w "$APP_PATH" ]; then
    echo "Found LoaderFlow.app in current folder: $APP_PATH"
    echo "Removing quarantine flags..."
    xattr -cr "$APP_PATH"
    echo "Cleaning up dist-info metadata that breaks codesign..."
    find "$APP_PATH/Contents/Frameworks" -type d -name "*.dist-info" -exec rm -rf {} + 2>/dev/null
    echo "Applying local code signature for Apple Silicon compatibility..."
    codesign --force --deep --sign - "$APP_PATH"
    echo ""
    echo "✅ FIX COMPLETE!"
    echo "You can now double-click LoaderFlow.app to open it."
elif [ -d "/Applications/LoaderFlow.app" ]; then
    echo "Found LoaderFlow.app in Applications folder: /Applications/LoaderFlow.app"
    echo "Removing quarantine flags..."
    xattr -cr "/Applications/LoaderFlow.app"
    echo "Cleaning up dist-info metadata that breaks codesign..."
    find "/Applications/LoaderFlow.app/Contents/Frameworks" -type d -name "*.dist-info" -exec rm -rf {} + 2>/dev/null
    echo "Applying local code signature for Apple Silicon compatibility..."
    codesign --force --deep --sign - "/Applications/LoaderFlow.app"
    echo ""
    echo "✅ FIX COMPLETE!"
    echo "You can now open LoaderFlow from your Applications folder (or Launchpad)!"
else
    echo "❌ ERROR: LoaderFlow.app not found or is read-only."
    echo ""
    echo "DID YOU OPEN THIS FROM THE .DMG FILE?"
    echo "If yes, you MUST drag LoaderFlow.app to the Applications folder FIRST!"
    echo "After copying it to Applications, run this script again."
fi

echo "=========================================================="
echo "You can close this terminal window now."
echo ""
