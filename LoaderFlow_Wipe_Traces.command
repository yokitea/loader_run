#!/bin/bash

# Clear screen
clear

echo "=========================================================="
echo "          LoaderFlow Data Wiping Utility"
echo "=========================================================="
echo "This utility will securely remove all LoaderFlow caches,"
echo "project histories (Local Storage), and temporary files"
echo "from this Mac."
echo ""
echo "WARNING: This will reset your LoaderFlow preferences and"
echo "forget the last loaded project title. Your actual video"
echo "files in the Target Folder will NOT be deleted."
echo ""
read -p "Press ENTER to continue or CTRL+C to cancel..."

echo ""
echo "Wiping WebKit Local Storage (Project History)..."
rm -rf ~/Library/WebKit/LoaderFlow 2>/dev/null

echo "Wiping Application Caches..."
rm -rf ~/Library/Caches/LoaderFlow 2>/dev/null

echo "Wiping Temporary System Folders..."
# Find and remove any temporary folders named LoaderFlow
for dir in $(find /private/var/folders -type d -name "LoaderFlow" 2>/dev/null); do
    rm -rf "$dir"
done

echo "Wiping Preferences..."
rm -rf ~/Library/Preferences/LoaderFlow* 2>/dev/null

echo ""
echo "✅ All traces of LoaderFlow have been successfully wiped."
echo "Your project data is now safe from prying eyes."
echo ""
echo "You can now safely move LoaderFlow.app to the Trash."
echo "=========================================================="
echo "You can close this terminal window now."
echo ""
