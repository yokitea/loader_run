=============================================================
         CARA INSTALL LOADERFLOW DI MAC
=============================================================

Karena aplikasi ini belum didaftarkan ke Apple Developer 
(memerlukan biaya berlangganan $99/tahun ke Apple), macOS 
akan memblokirnya dengan pesan "App is damaged" atau 
"Developer cannot be verified".

Ini SANGAT NORMAL dan AMAN. 

KHUSUS PENGGUNA MACOS 15 SEQUOIA (TERBARU)
--------------------------------------------------
Apple telah menghapus fitur "Klik Kanan -> Open". Ikuti cara ini:
1. Drag (geser) icon LoaderFlow ke folder Applications.
2. Double-click LoaderFlow di Applications. Nanti akan muncul error. Klik "Done/OK".
3. Buka System Settings (Pengaturan Sistem) -> Privacy & Security.
4. Scroll ke bawah, cari tulisan "LoaderFlow was blocked...".
5. Klik tombol "Open Anyway" (Tetap Buka).
6. Masukkan password Mac kamu, dan aplikasi akan terbuka.

ATAU CARA CEPAT VIA TERMINAL (UNTUK SEMUA MACOS):
--------------------------------------------------
1. Pastikan LoaderFlow sudah di-copy ke folder Applications.
2. Buka aplikasi Terminal (tekan Cmd+Space lalu ketik Terminal).
3. Copy dan Paste baris perintah berikut ini lalu tekan Enter:
   xattr -cr /Applications/LoaderFlow.app
4. Selesai! Kamu bisa langsung double-click LoaderFlow di Applications.

CARA KLIK KANAN (HANYA UNTUK MACOS 14 SONOMA KE BAWAH)
--------------------------------------------------
1. Drag (geser) icon LoaderFlow ke folder Applications.
2. Buka Finder -> Applications.
3. JANGAN di-double click!
4. KLIK KANAN (atau tahan tombol Control + Klik) icon LoaderFlow.
5. Pilih "Open". Akan muncul peringatan, klik "Open" sekali lagi.
6. Selesai! Selanjutnya kamu bisa buka aplikasinya dengan normal.
