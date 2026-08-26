#!/bin/bash

# Clear screen
clear

echo "=========================================================="
echo "          LoaderFlow Full Uninstaller"
echo "=========================================================="
echo "This utility will completely remove LoaderFlow from this Mac,"
echo "including the application, SDKs, caches, and preferences."
echo ""
echo "You will be prompted for your Mac password to remove"
echo "the application and system receipts."
echo ""
read -p "Press ENTER to continue or CTRL+C to cancel..."

echo ""
echo "Requesting administrator privileges..."
osascript -e 'do shell script "rm -rf /Applications/LoaderFlow.app; pkgutil --forget LoaderFlow >/dev/null 2>&1; rm -rf /private/var/db/receipts/LoaderFlow.*" with administrator privileges'

echo "Removing Application Support (Engines & DB)..."
rm -rf ~/Library/Application\ Support/LoaderFlow 2>/dev/null
rm -rf ~/.loaderflow 2>/dev/null
rm -rf ~/LoaderFlow 2>/dev/null

echo "Wiping WebKit Local Storage & Caches..."
rm -rf ~/Library/WebKit/LoaderFlow 2>/dev/null
rm -rf ~/Library/Caches/LoaderFlow 2>/dev/null

echo "Wiping Temporary Folders..."
# Find and remove any temporary folders named LoaderFlow
for dir in $(find /private/var/folders -type d -name "LoaderFlow" 2>/dev/null); do
    rm -rf "$dir"
done
rm -rf /tmp/LoaderFlow* 2>/dev/null
rm -rf /tmp/arri_meta* 2>/dev/null

echo "Wiping Preferences..."
rm -rf ~/Library/Preferences/LoaderFlow* 2>/dev/null

echo ""
echo "✅ LoaderFlow has been completely uninstalled from this Mac."
echo "=========================================================="
echo "You can close this terminal window now."
echo ""
