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

echo "Copying RED SDK dylibs..."
cp -v RED/R3DSDK/R3DSDKv9_2_1/Redistributable/mac/*.dylib cli/transcoders/red/

export MACOSX_DEPLOYMENT_TARGET=10.13

echo "Temporarily hiding Homebrew OpenSSL to ensure Mojave compatibility..."
mv /usr/local/lib/libcrypto.3.dylib /usr/local/lib/libcrypto.3.dylib.bak 2>/dev/null || true
mv /usr/local/lib/libssl.3.dylib /usr/local/lib/libssl.3.dylib.bak 2>/dev/null || true

python3 build.py --skip-frontend

echo "Restoring Homebrew OpenSSL..."
mv /usr/local/lib/libcrypto.3.dylib.bak /usr/local/lib/libcrypto.3.dylib 2>/dev/null || true
mv /usr/local/lib/libssl.3.dylib.bak /usr/local/lib/libssl.3.dylib 2>/dev/null || true

echo ""
echo "Packaging into PKG Installer..."
if [ -d "/tmp/loaderflow_dist/LoaderFlow.app" ]; then
    # Fix permissions via /tmp staging for exFAT compatibility
    echo "Fixing permissions via /tmp staging for exFAT compatibility..."
    rm -rf /tmp/loaderflow_staging
    mkdir -p /tmp/loaderflow_staging
    cp -r "/tmp/loaderflow_dist/LoaderFlow.app" "/tmp/loaderflow_staging/"
    chmod -R 755 "/tmp/loaderflow_staging/LoaderFlow.app"

    echo "Running pkgbuild in /tmp to prevent exFAT infinite loops..."
    pkgbuild --component "/tmp/loaderflow_staging/LoaderFlow.app" --install-location "/Applications" --scripts build_scripts/pkg_scripts "/tmp/loaderflow_staging/LoaderFlow.pkg"
    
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
