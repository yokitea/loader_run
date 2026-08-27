#!/bin/bash
echo "==================================================="
echo "LoaderFlow Linux Build Script"
echo "==================================================="
echo ""
echo "Please ensure Python 3, Node.js, and PyWebView dependencies are installed."
echo "Ubuntu/Debian: sudo apt install python3-venv npm libcairo2-dev pkg-config python3-dev gir1.2-gtk-3.0 gir1.2-webkit2-4.1"
echo "Rocky/RHEL/Fedora: sudo dnf install python3-devel npm cairo-devel pkgconf-pkg-config gobject-introspection-devel gtk3-devel webkit2gtk3-devel"
echo ""
read -p "Press Enter to continue..."

DIR="$( cd "$( dirname "${BASH_SOURCE[0]}" )" && pwd )"
cd "$DIR"

if [ ! -d ".venv" ]; then
    echo "Creating virtual environment..."
    python3 -m venv .venv
fi

source .venv/bin/activate
pip install --upgrade pip

python3 build.py "$@"

echo ""
echo "Build process finished! Check the 'dist' folder."
read -p "Press Enter to exit..."
