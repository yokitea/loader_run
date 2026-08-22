#!/usr/bin/env python3
"""
LoaderFlow Trial Extender (Portable Mini App for Beta Testers)
=============================================================
Allows authorized beta testers to extend their trial period:
- Initial Trial: 30 Days
- Extension 1: +15 Days (Slot 1)
- Extension 2: +7 Days (Slot 2)
- Extension 3+: Limit Reached (Max 2 extensions total)
"""

import os
import sys
import json
import base64
import time
from pathlib import Path

# Registry configuration
REGISTRY_DIR = Path.home() / ".loaderflow"
REGISTRY_FILE = REGISTRY_DIR / ".registry"
LICENSE_FILE = REGISTRY_DIR / "loaderflow.lic"

INITIAL_TRIAL_DAYS = 30
FIRST_EXTENSION_DAYS = 15
SECOND_EXTENSION_DAYS = 7
MAX_EXTENSIONS = 2

def get_status():
    """Reads current trial and extension status."""
    REGISTRY_DIR.mkdir(parents=True, exist_ok=True)
    
    # Check if official PRO license exists
    if LICENSE_FILE.exists():
        try:
            with open(LICENSE_FILE, "r") as f:
                data = json.load(f)
                payload = json.loads(base64.b64decode(data["payload"]).decode("utf-8"))
                return {
                    "is_licensed": True,
                    "email": payload.get("email", "Licensed User"),
                    "tier": payload.get("tier", "PRO")
                }
        except Exception:
            pass

    if not REGISTRY_FILE.exists():
        # First-time initialization
        now = time.time()
        reg_data = {
            "first_launch": now,
            "trial_duration_days": INITIAL_TRIAL_DAYS,
            "extension_count": 0,
            "extension_history": []
        }
        encoded = base64.b64encode(json.dumps(reg_data).encode("utf-8")).decode("utf-8")
        with open(REGISTRY_FILE, "w") as f:
            f.write(encoded)
        return {
            "is_licensed": False,
            "days_left": INITIAL_TRIAL_DAYS,
            "is_expired": False,
            "extension_count": 0,
            "max_extensions": MAX_EXTENSIONS,
            "can_extend": True,
            "next_extension_days": FIRST_EXTENSION_DAYS
        }

    try:
        with open(REGISTRY_FILE, "r") as f:
            encoded = f.read().strip()
            data = json.loads(base64.b64decode(encoded).decode("utf-8"))
            first_launch = data.get("first_launch", time.time())
            trial_duration_days = data.get("trial_duration_days", INITIAL_TRIAL_DAYS)
            extension_count = data.get("extension_count", 0)

        elapsed_days = (time.time() - first_launch) / (24 * 3600)
        days_left = max(0, trial_duration_days - elapsed_days)
        is_expired = days_left <= 0
        can_extend = extension_count < MAX_EXTENSIONS
        next_extension_days = FIRST_EXTENSION_DAYS if extension_count == 0 else (SECOND_EXTENSION_DAYS if extension_count == 1 else 0)

        return {
            "is_licensed": False,
            "days_left": int(days_left),
            "is_expired": is_expired,
            "extension_count": extension_count,
            "max_extensions": MAX_EXTENSIONS,
            "can_extend": can_extend,
            "next_extension_days": next_extension_days
        }
    except Exception:
        return {
            "is_licensed": False,
            "days_left": 0,
            "is_expired": True,
            "extension_count": MAX_EXTENSIONS,
            "max_extensions": MAX_EXTENSIONS,
            "can_extend": False,
            "next_extension_days": 0
        }

def extend_trial():
    """Applies the next extension slot."""
    REGISTRY_DIR.mkdir(parents=True, exist_ok=True)
    try:
        if not REGISTRY_FILE.exists():
            get_status() # Initialize

        with open(REGISTRY_FILE, "r") as f:
            encoded = f.read().strip()
            data = json.loads(base64.b64decode(encoded).decode("utf-8"))

        ext_count = data.get("extension_count", 0)
        history = data.get("extension_history", [])

        if ext_count >= MAX_EXTENSIONS:
            return False, "Batas perpanjangan trial beta sudah habis!\nAnda sudah menggunakan 2x kesempatan perpanjangan (+15 hari & +7 hari).\n\nSilakan hubungi developer untuk aktivasi lisensi resmi LoaderFlow."

        if ext_count == 0:
            added_days = FIRST_EXTENSION_DAYS
            new_ext_count = 1
            msg = f"🎉 Berhasil!\nMasa Trial LoaderFlow Anda telah diperpanjang +{FIRST_EXTENSION_DAYS} Hari.\n(Slot 1 dari {MAX_EXTENSIONS} terpakai)"
        elif ext_count == 1:
            added_days = SECOND_EXTENSION_DAYS
            new_ext_count = 2
            msg = f"🎉 Berhasil!\nMasa Trial LoaderFlow Anda telah diperpanjang +{SECOND_EXTENSION_DAYS} Hari.\n(Slot 2 dari {MAX_EXTENSIONS} terpakai - ini adalah perpanjangan terakhir)"
        else:
            return False, "Batas perpanjangan trial habis."

        now = time.time()
        history.append({
            "extended_at": now,
            "days_added": added_days,
            "stage": new_ext_count
        })

        data["first_launch"] = now
        data["trial_duration_days"] = added_days
        data["extension_count"] = new_ext_count
        data["extension_history"] = history

        new_encoded = base64.b64encode(json.dumps(data).encode("utf-8")).decode("utf-8")
        with open(REGISTRY_FILE, "w") as f:
            f.write(new_encoded)

        return True, msg
    except Exception as e:
        return False, f"Gagal memperbarui trial: {str(e)}"

# ─────────────────────────────────────────────────────────────
# GUI Launcher (Tkinter modern dark cinema UI)
# ─────────────────────────────────────────────────────────────
def run_gui():
    try:
        import tkinter as tk
        from tkinter import messagebox
    except ImportError:
        run_cli()
        return

    root = tk.Tk()
    root.title("LoaderFlow - Beta Trial Extender")
    root.geometry("480x420")
    root.resizable(False, False)
    root.configure(bg="#0f172a")

    # Center window
    screen_w = root.winfo_screenwidth()
    screen_h = root.winfo_screenheight()
    x = (screen_w - 480) // 2
    y = (screen_h - 420) // 2
    root.geometry(f"480x420+{x}+{y}")

    # Header
    header_frame = tk.Frame(root, bg="#1e293b", padx=20, pady=15)
    header_frame.pack(fill="x")

    title_lbl = tk.Label(header_frame, text="🎬 LoaderFlow Beta Extender", font=("Helvetica", 16, "bold"), fg="#f8fafc", bg="#1e293b")
    title_lbl.pack(anchor="w")

    subtitle_lbl = tk.Label(header_frame, text="Mekanisme Perpanjangan Masa Uji Coba Beta Tester", font=("Helvetica", 10), fg="#94a3b8", bg="#1e293b")
    subtitle_lbl.pack(anchor="w", pady=(2, 0))

    # Content Container
    content_frame = tk.Frame(root, bg="#0f172a", padx=25, pady=20)
    content_frame.pack(fill="both", expand=True)

    status_card = tk.Frame(content_frame, bg="#1e293b", bd=1, relief="solid", padx=15, pady=12)
    status_card.pack(fill="x", pady=(0, 15))

    status_title = tk.Label(status_card, text="STATUS APLIKASI", font=("Helvetica", 9, "bold"), fg="#38bdf8", bg="#1e293b")
    status_title.pack(anchor="w")

    status_val = tk.Label(status_card, text="Memeriksa status...", font=("Helvetica", 13, "bold"), fg="#f8fafc", bg="#1e293b")
    status_val.pack(anchor="w", pady=(4, 0))

    # Slots Info Frame
    slots_frame = tk.Frame(content_frame, bg="#0f172a")
    slots_frame.pack(fill="x", pady=(0, 15))

    slot1_lbl = tk.Label(slots_frame, text="• Ekstensi 1 (+15 Hari): Menunggu...", font=("Helvetica", 10), fg="#94a3b8", bg="#0f172a")
    slot1_lbl.pack(anchor="w", pady=2)

    slot2_lbl = tk.Label(slots_frame, text="• Ekstensi 2 (+7 Hari): Menunggu...", font=("Helvetica", 10), fg="#94a3b8", bg="#0f172a")
    slot2_lbl.pack(anchor="w", pady=2)

    action_btn = tk.Button(
        content_frame,
        text="Perpanjang Masa Trial",
        font=("Helvetica", 11, "bold"),
        bg="#10b981",
        fg="#ffffff",
        activebackground="#059669",
        activeforeground="#ffffff",
        relief="flat",
        cursor="hand2",
        pady=10
    )
    action_btn.pack(fill="x", pady=(10, 5))

    note_lbl = tk.Label(
        content_frame,
        text="*Setelah jatah 2x perpanjangan habis, silakan hubungi admin untuk lisensi resmi.",
        font=("Helvetica", 8),
        fg="#64748b",
        bg="#0f172a",
        wraplength=420,
        justify="center"
    )
    note_lbl.pack(fill="x", pady=(8, 0))

    def refresh_ui():
        st = get_status()
        if st.get("is_licensed"):
            status_val.config(text=f"PRO LICENSE ACTIVE ({st.get('email')})", fg="#10b981")
            slot1_lbl.config(text="• Status: Lisensi Resmi Aktif Permanen", fg="#10b981")
            slot2_lbl.config(text="• Tidak memerlukan perpanjangan trial", fg="#94a3b8")
            action_btn.config(text="Lisensi Sudah Aktif", state="disabled", bg="#334155", fg="#94a3b8")
            return

        days_left = st["days_left"]
        is_expired = st["is_expired"]
        ext_count = st["extension_count"]
        can_extend = st["can_extend"]
        next_days = st["next_extension_days"]

        if is_expired:
            status_val.config(text="TRIAL TELAH HABIS (Expired)", fg="#ef4444")
        else:
            status_val.config(text=f"TRIAL AKTIF ({days_left} Hari Tersisa)", fg="#10b981" if days_left > 5 else "#f59e0b")

        if ext_count == 0:
            slot1_lbl.config(text="• Slot 1 (+15 Hari): SIAP DIGUNAKAN", fg="#38bdf8")
            slot2_lbl.config(text="• Slot 2 (+7 Hari): Belum Terpakai", fg="#94a3b8")
            action_btn.config(text="⚡ Perpanjang Trial (+15 Hari)", state="normal", bg="#10b981", fg="#ffffff")
        elif ext_count == 1:
            slot1_lbl.config(text="• Slot 1 (+15 Hari): SUDAH TERPAKAI", fg="#10b981")
            slot2_lbl.config(text="• Slot 2 (+7 Hari): SIAP DIGUNAKAN (Terakhir)", fg="#f59e0b")
            action_btn.config(text="⚡ Perpanjang Trial (+7 Hari)", state="normal", bg="#f59e0b", fg="#000000")
        else:
            slot1_lbl.config(text="• Slot 1 (+15 Hari): SUDAH TERPAKAI", fg="#10b981")
            slot2_lbl.config(text="• Slot 2 (+7 Hari): SUDAH TERPAKAI", fg="#10b981")
            action_btn.config(text="Batas Perpanjangan Habis", state="disabled", bg="#334155", fg="#94a3b8")

    def on_extend():
        ok, msg = extend_trial()
        if ok:
            messagebox.showinfo("Trial Diperpanjang", msg)
        else:
            messagebox.showwarning("Informasi", msg)
        refresh_ui()

    action_btn.config(command=on_extend)
    refresh_ui()
    root.mainloop()

# ─────────────────────────────────────────────────────────────
# CLI Fallback Launcher
# ─────────────────────────────────────────────────────────────
def run_cli():
    print("\n========================================================")
    print("      🎬 LOADERFLOW - PORTABLE TRIAL EXTENDER")
    print("========================================================")
    st = get_status()

    if st.get("is_licensed"):
        print(f"\n[✓] Status: LISENSI RESMI AKTIF ({st.get('email')})")
        print("[✓] Lisensi berlaku permanen. Tidak butuh perpanjangan trial.")
        input("\nTekan Enter untuk keluar...")
        return

    days_left = st["days_left"]
    is_expired = st["is_expired"]
    ext_count = st["extension_count"]
    can_extend = st["can_extend"]
    next_days = st["next_extension_days"]

    print(f"\nStatus Saat Ini : {'TRIAL EXPIRED (HABIS)' if is_expired else f'TRIAL AKTIF ({days_left} Hari Tersisa)'}")
    print(f"Riwayat Ekstensi: {ext_count} dari {MAX_EXTENSIONS} slot terpakai")
    print("--------------------------------------------------------")
    print(f"Slot 1 (+15 Hari): {'TERPAKAI' if ext_count >= 1 else 'TERSEDIA'}")
    print(f"Slot 2 (+7 Hari) : {'TERPAKAI' if ext_count >= 2 else ('TERSEDIA (Slot Terakhir)' if ext_count == 1 else 'TERSEDIA')}")
    print("--------------------------------------------------------")

    if not can_extend:
        print("\n[!] Batas perpanjangan trial beta sudah habis.")
        print("[!] Silakan hubungi developer untuk mendapatkan lisensi resmi LoaderFlow.")
        input("\nTekan Enter untuk keluar...")
        return

    print(f"\nApakah Anda ingin memperpanjang masa trial +{next_days} Hari?")
    choice = input("Ketik [Y] untuk perpanjang, atau [N] untuk batal: ").strip().lower()

    if choice in ['y', 'yes', 'ya']:
        ok, msg = extend_trial()
        print("\n" + msg)
    else:
        print("\nPerpanjangan dibatalkan.")

    input("\nTekan Enter untuk keluar...")

if __name__ == "__main__":
    if "--cli" in sys.argv or not os.environ.get("DISPLAY", "") and sys.platform.startswith("linux"):
        run_cli()
    else:
        try:
            run_gui()
        except Exception:
            run_cli()
