#!/bin/bash
echo "==================================================="
echo "LoaderFlow Studio Edition (v1.1) Mac Build Script"
echo "Flagship Production & High-End DIT Suite"
echo "==================================================="
echo ""
echo "Please ensure Python 3 and Node.js are installed."
echo "This script will download FFmpeg for macOS, build"
echo "the frontend, and compile LoaderFlow Studio.app"
echo ""

cd "$(dirname "$0")"

export MACOSX_DEPLOYMENT_TARGET=10.15
export LOADERFLOW_EDITION=STUDIO

echo "Cleaning previous build artifacts..."
rm -rf /tmp/loaderflow_work /tmp/loaderflow_dist /tmp/loaderflow_staging /tmp/loaderflow_dmg_staging

python3 build.py --studio

echo ""
echo "Packaging into Studio PKG Installer..."
if [ -d "/tmp/loaderflow_dist/LoaderFlow Studio.app" ]; then
    # Fix permissions via /tmp staging for exFAT compatibility
    echo "Fixing permissions via /tmp staging for exFAT compatibility..."
    rm -rf /tmp/loaderflow_staging
    mkdir -p "/tmp/loaderflow_staging/root"
    cp -R "/tmp/loaderflow_dist/LoaderFlow Studio.app" "/tmp/loaderflow_staging/root/LoaderFlow Studio.app"
    chmod -R 755 "/tmp/loaderflow_staging/root/LoaderFlow Studio.app"

    echo "Auditing staging bundle for forbidden Windows & Linux artifacts..."
    FORBIDDEN=$(find "/tmp/loaderflow_staging/root" -type f \( -name "*.exe" -o -name "*.dll" -o -name "*.bat" -o -name "*.cmd" -o -name "*.lib" -o -name "._*" \))
    if [ -n "$FORBIDDEN" ]; then
        echo "❌ CRITICAL AUDIT FAILURE: Found forbidden files in staging bundle:"
        echo "$FORBIDDEN"
        echo "Aborting PKG build!"
        exit 1
    fi
    STUDIO_ENGINE=$(find "/tmp/loaderflow_staging/root/LoaderFlow Studio.app" -name "decklink_output_engine" -type f)
    if [ -z "$STUDIO_ENGINE" ]; then
        echo "❌ CRITICAL AUDIT FAILURE: decklink_output_engine Mach-O binary not found in Studio bundle!"
        exit 1
    fi
    echo "✅ Platform Audit PASSED: 0 Windows/Linux components found. Verified Studio native engine: $STUDIO_ENGINE"

    echo "Running pkgbuild in /tmp for LoaderFlow Studio (Non-Relocatable Fixed Destination)..."
    pkgbuild --root "/tmp/loaderflow_staging/root" --identifier "com.cbus.loaderflow.studio.pkg" --version "1.1.0" --install-location "/Applications" --scripts build_scripts/pkg_scripts "/tmp/loaderflow_staging/LoaderFlow_Studio_component.pkg"
    
    echo "Adding Custom Background to Installer..."
    productbuild --synthesize --package "/tmp/loaderflow_staging/LoaderFlow_Studio_component.pkg" "/tmp/loaderflow_staging/Distribution.xml"
    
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
title.text = 'LoaderFlow Studio v1.1 (Flagship Production Edition)'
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
    productbuild --distribution "/tmp/loaderflow_staging/Distribution.xml" --resources "/tmp/loaderflow_staging/resources" --package-path "/tmp/loaderflow_staging" "/tmp/loaderflow_staging/LoaderFlow_Studio.pkg"

    echo "Copying PKG to dist folder before DMG creation..."
    cp "/tmp/loaderflow_staging/LoaderFlow_Studio.pkg" dist/LoaderFlow_Studio.pkg
    
    echo "PKG successfully created in dist!"
    
    echo ""
    echo "Packaging PKG into DMG..."
    if [ -f "dist/LoaderFlow_Studio.pkg" ]; then
        # Use dmgbuild on the dist file
        dmgbuild -s dmg_settings_studio.py "LoaderFlow Studio" "/tmp/loaderflow_staging/LoaderFlow_Studio-Mac.dmg"
        echo "DMG successfully created!"
        
        # Copy the final DMG back to the exFAT drive
        echo "Copying final DMG to dist folder..."
        cp "/tmp/loaderflow_staging/LoaderFlow_Studio-Mac.dmg" dist/
        echo "Copy complete!"
    else
        echo "Warning: LoaderFlow_Studio.pkg not found in staging. Skipping DMG creation."
    fi
    
    rm -rf /tmp/loaderflow_staging
    rm -rf /tmp/loaderflow_dist
    rm -rf /tmp/loaderflow_work
else
    echo "Warning: LoaderFlow Studio.app not found in /tmp/loaderflow_dist. Skipping Packaging."
fi

echo ""
echo "Build process finished! Check the 'dist' folder for LoaderFlow_Studio.pkg & LoaderFlow_Studio-Mac.dmg."
