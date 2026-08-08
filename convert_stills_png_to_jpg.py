import os
import json
import sys
from PIL import Image

def convert_image(png_path):
    jpg_path = png_path[:-4] + '.jpg'
    try:
        # Buka gambar, convert ke RGB (krn JPG gak support Alpha/Transparan)
        img = Image.open(png_path)
        img = img.convert('RGB')
        # Save dengan kualitas 90 (High Quality, ukuran file kecil)
        img.save(jpg_path, 'JPEG', quality=90)
        # Hapus PNG asli biar lega SSD-nya
        os.remove(png_path)
        return jpg_path
    except Exception as e:
        print(f"Failed to convert {png_path}: {e}")
        return None

def update_json(json_path):
    try:
        with open(json_path, 'r') as f:
            content = f.read()
        
        # Replace semua kemunculan akhiran PNG jadi JPG di dalam JSON
        new_content = content.replace('_Still.png', '_Still.jpg')
        new_content = new_content.replace('_RawThumb.png', '_RawThumb.jpg')
        new_content = new_content.replace('_temp.png', '_temp.jpg')
        new_content = new_content.replace('_Still_LUT1.png', '_Still_LUT1.jpg')
        new_content = new_content.replace('_Still_LUT2.png', '_Still_LUT2.jpg')
        new_content = new_content.replace('_Still_Log.png', '_Still_Log.jpg')
        
        if new_content != content:
            with open(json_path, 'w') as f:
                f.write(new_content)
            print(f"Updated metadata JSON: {os.path.basename(json_path)}")
    except Exception as e:
        print(f"Failed to update {json_path}: {e}")

def main(root_dir):
    print(f"Scanning directory: {root_dir}")
    print("Mencari file PNG hasil grab still lama...")
    
    # 1. Cari dan convert semua file gambar PNG
    png_files = []
    for root, dirs, files in os.walk(root_dir):
        for f in files:
            if f.endswith('.png') and ('_Still' in f or '_RawThumb' in f or '_temp' in f):
                png_files.append(os.path.join(root, f))
    
    if not png_files:
        print("Tidak ada PNG yang perlu di-convert. Aman!")
    else:
        print(f"Ketemu {len(png_files)} file PNG raksasa. Mulai convert ke JPG...")
        for i, png in enumerate(png_files):
            print(f"[{i+1}/{len(png_files)}] Mengubah -> {os.path.basename(png)}")
            convert_image(png)
            
    # 2. Update file JSON (shoot_list.json, proxy_metadata.json, dll)
    print("\nMemperbarui path di file JSON...")
    json_files = []
    for root, dirs, files in os.walk(root_dir):
        for f in files:
            if f.endswith('.json'):
                json_files.append(os.path.join(root, f))
                
    for jf in json_files:
        update_json(jf)
        
    print("\nDONE! Semua PNG berhasil diubah jadi JPG. SSD Farid tertolong! 🎉")

if __name__ == '__main__':
    if len(sys.argv) < 2:
        print("Cara pakai: python3 convert_stills_png_to_jpg.py <folder_target>")
        sys.exit(1)
    
    target = sys.argv[1]
    if not os.path.exists(target):
        print(f"Error: Folder {target} tidak ditemukan!")
        sys.exit(1)
        
    main(target)
