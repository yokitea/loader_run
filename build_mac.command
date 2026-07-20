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
export MACOSX_DEPLOYMENT_TARGET=10.13
python3 build.py

echo ""
echo "Packaging into PKG Installer..."
if [ -d "dist/LoaderFlow.app" ]; then
    # Build the PKG directly from the .app (preserves symlinks and permissions perfectly)
    pkgbuild --component dist/LoaderFlow.app --install-location "/Applications" --scripts build_scripts/pkg_scripts dist/LoaderFlow.pkg
    echo "PKG successfully created!"
    
    echo ""
    echo "Packaging PKG into DMG..."
    if [ -f "dist/LoaderFlow.pkg" ]; then
        dmgbuild -s dmg_settings.py "LoaderFlow" dist/LoaderFlow-Mac.dmg
        echo "DMG successfully created!"
    else
        echo "Warning: LoaderFlow.pkg not found. Skipping DMG creation."
    fi
else
    echo "Warning: LoaderFlow.app not found in dist. Skipping Packaging."
fi

echo ""
echo "Build process finished! Check the 'dist' folder for the .dmg installer."
