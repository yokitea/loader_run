#!/bin/bash
echo "==================================================="
echo "LoaderFlow Mac Build Script"
echo "==================================================="
echo ""
echo "Please ensure Python 3 and Node.js are installed."
echo "This script will download FFmpeg for macOS, build"
echo "the frontend, and compile everything into a .app"
echo ""

cd "$(dirname "$0")"



export MACOSX_DEPLOYMENT_TARGET=10.15
export LOADERFLOW_EDITION=PRO

echo "Cleaning previous build artifacts & studio temp..."
rm -rf /tmp/loaderflow_work /tmp/loaderflow_dist /tmp/loaderflow_staging /tmp/loaderflow_dmg_staging
rm -rf ~/Library/Caches/pywebview
rm -f EDITION_STUDIO

python3 build.py

echo ""
echo "Packaging into PKG Installer..."
if [ -d "/tmp/loaderflow_dist/LoaderFlow.app" ]; then
    # Fix permissions via /tmp staging for exFAT compatibility
    echo "Fixing permissions via /tmp staging for exFAT compatibility..."
    rm -rf /tmp/loaderflow_staging
    mkdir -p "/tmp/loaderflow_staging/root"
    cp -R "/tmp/loaderflow_dist/LoaderFlow.app" "/tmp/loaderflow_staging/root/LoaderFlow Pro.app"
    chmod -R 755 "/tmp/loaderflow_staging/root/LoaderFlow Pro.app"

    echo "Auditing staging bundle for forbidden Windows & Linux artifacts..."
    FORBIDDEN=$(find "/tmp/loaderflow_staging/root" -type f \( -name "*.exe" -o -name "*.dll" -o -name "*.bat" -o -name "*.cmd" -o -name "*.lib" -o -name "._*" \))
    if [ -n "$FORBIDDEN" ]; then
        echo "❌ CRITICAL AUDIT FAILURE: Found forbidden files in staging bundle:"
        echo "$FORBIDDEN"
        echo "Aborting PKG build!"
        exit 1
    fi
    NATIVE_FOUND=$(find "/tmp/loaderflow_staging/root/LoaderFlow Pro.app" -type d -name "native")
    if [ -n "$NATIVE_FOUND" ]; then
        echo "❌ CRITICAL AUDIT FAILURE: Found 'native' directory in LoaderFlow Pro bundle:"
        echo "$NATIVE_FOUND"
        echo "Aborting PKG build!"
        exit 1
    fi
    echo "✅ Platform Audit PASSED: 0 Windows/Linux components and 0 native engine remnants found in Pro."

    echo "Running pkgbuild in /tmp for LoaderFlow Pro (Non-Relocatable Fixed Destination)..."
    pkgbuild --root "/tmp/loaderflow_staging/root" --identifier "com.cbus.loaderflow.pro.pkg" --version "1.1.0" --install-location "/Applications" --scripts build_scripts/pkg_scripts_pro "/tmp/loaderflow_staging/LoaderFlow_component.pkg"
    
    echo "Adding Custom Background to Installer..."
    productbuild --synthesize --package "/tmp/loaderflow_staging/LoaderFlow_component.pkg" "/tmp/loaderflow_staging/Distribution.xml"
    
    mkdir -p "/tmp/loaderflow_staging/resources"
    if [ -f "/Users/rush/Downloads/backup/splash_concept_tactical_1785846783608.png" ]; then
        cp "/Users/rush/Downloads/backup/splash_concept_tactical_1785846783608.png" "/tmp/loaderflow_staging/resources/background_orig.png"
    else
        cp "Splash_Screen.png" "/tmp/loaderflow_staging/resources/background_orig.png"
    fi
    
    # Use macOS built-in sips to crop the image to the standard installer sidebar aspect ratio (164x314)
    orig_h=$(sips -g pixelHeight "/tmp/loaderflow_staging/resources/background_orig.png" | tail -n1 | awk '{print $2}')
    target_w=$(echo "$orig_h * 164 / 314" | bc)
    sips -c $orig_h $target_w "/tmp/loaderflow_staging/resources/background_orig.png" --out "/tmp/loaderflow_staging/resources/background.png"

    
    python3 -c "
import xml.etree.ElementTree as ET
tree = ET.parse('/tmp/loaderflow_staging/Distribution.xml')
root = tree.getroot()
title = ET.Element('title')
title.text = 'LoaderFlow v1.1 (Hardware-Aware Edition)'
bg = ET.Element('background', file='background.png', alignment='topleft', scaling='tofit')
bg.set('mime-type', 'image/png')
bg_dark = ET.Element('background-darkAqua', file='background.png', alignment='topleft', scaling='tofit')
bg_dark.set('mime-type', 'image/png')
root.insert(0, title)
root.insert(1, bg)
root.insert(2, bg_dark)
tree.write('/tmp/loaderflow_staging/Distribution.xml')
"
    
    echo "Building Final PKG..."
    productbuild --distribution "/tmp/loaderflow_staging/Distribution.xml" --resources "/tmp/loaderflow_staging/resources" --package-path "/tmp/loaderflow_staging" "/tmp/loaderflow_staging/LoaderFlow.pkg"

    echo "Copying PKG to dist folder before DMG creation..."
    cp "/tmp/loaderflow_staging/LoaderFlow.pkg" dist/LoaderFlow.pkg
    
    echo "PKG successfully created in dist!"
    
    echo ""
    echo "Packaging PKG into DMG..."
    if [ -f "dist/LoaderFlow.pkg" ]; then
        # Use dmgbuild on the dist file
        dmgbuild -s dmg_settings.py "LoaderFlow" "/tmp/loaderflow_staging/LoaderFlow-Mac.dmg"
        echo "DMG successfully created!"
        
        # Copy the final DMG back to the exFAT drive
        echo "Copying final DMG to dist folder..."
        cp "/tmp/loaderflow_staging/LoaderFlow-Mac.dmg" dist/
        echo "Copy complete!"
    else
        echo "Warning: LoaderFlow.pkg not found in staging. Skipping DMG creation."
    fi
    
    rm -rf /tmp/loaderflow_staging
    rm -rf /tmp/loaderflow_dist
    rm -rf /tmp/loaderflow_work
else
    echo "Warning: LoaderFlow.app not found in /tmp/loaderflow_dist. Skipping Packaging."
fi

echo ""
echo "Build process finished! Check the 'dist' folder for the .dmg installer."
