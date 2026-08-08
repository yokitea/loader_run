#!/bin/bash
echo "================================================="
echo "   LoaderFlow - PNG to JPG Stills Converter"
echo "================================================="
echo ""

# Pop up native macOS folder selector
TARGET_DIR=$(osascript -e 'try' -e 'set theFolder to choose folder with prompt "Pilih Folder Kerjaan LoaderFlow yang mau di-convert (contoh: DIT_SHOOT_DAY_01):"' -e 'POSIX path of theFolder' -e 'end try')

if [ -z "$TARGET_DIR" ]; then
    echo "❌ Batal: Tidak ada folder yang dipilih."
    echo ""
    echo "Tekan Enter untuk keluar..."
    read -r
    exit 0
fi

echo "📁 Folder Terpilih: $TARGET_DIR"
echo "Memulai proses konversi... Mohon tunggu sebentar!"
echo ""

# Get script directory
DIR="$( cd "$( dirname "${BASH_SOURCE[0]}" )" && pwd )"

# Run python script
if [ -f "$DIR/.venv/bin/activate" ]; then
    source "$DIR/.venv/bin/activate"
fi

python3 "$DIR/convert_stills_png_to_jpg.py" "$TARGET_DIR"

echo ""
echo "================================================="
echo "✅ SELESAI! Silakan cek folder Anda."
echo "Tekan Enter untuk menutup jendela ini..."
read -r
exit 0
