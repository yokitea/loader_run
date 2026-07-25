#!/usr/bin/env python3
import os
from pathlib import Path
import sys

def main():
    print("=======================================")
    print("      LoaderFlow Trial Extender")
    print("=======================================")
    
    trial_file = Path.home() / ".loaderflow_trial"
    
    if trial_file.exists():
        try:
            trial_file.unlink()
            print("\n[+] SUCCESS!")
            print("[+] The trial file has been deleted.")
            print("[+] Next time you open LoaderFlow, it will automatically grant a new 30-day trial.")
        except Exception as e:
            print(f"\n[!] ERROR: Failed to reset trial. Details: {e}")
    else:
        print("\n[+] SUCCESS!")
        print("[+] Trial file already cleared or does not exist.")
        print("[+] Next time you open LoaderFlow, it will automatically grant a new 30-day trial.")
        
    input("\nPress Enter to exit...")

if __name__ == "__main__":
    main()
