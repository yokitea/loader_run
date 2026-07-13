import os
import subprocess
import sys

def add_ffmpeg_to_path():
    """Adds standard WinGet install locations of FFmpeg to PATH if not already present."""
    # Check if ffmpeg is already callable
    try:
        subprocess.run(["ffmpeg", "-version"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return
    except FileNotFoundError:
        pass

    # Look for WinGet Gyan.FFmpeg
    winget_packages_dir = r"C:\Users\anjay\AppData\Local\Microsoft\WinGet\Packages"
    if os.path.exists(winget_packages_dir):
        for root, dirs, files in os.walk(winget_packages_dir):
            if "ffmpeg.exe" in files:
                # Found it! Add to path
                bin_dir = root
                os.environ["PATH"] = bin_dir + os.pathsep + os.environ["PATH"]
                print(f"INFO: Added FFmpeg from {bin_dir} to environment PATH.")
                return

def create_mock_card(dest_dir):
    """Creates a mock camera card directory structure with real playable video files using ffmpeg."""
    add_ffmpeg_to_path()
    
    print(f"Creating mock camera card in: {dest_dir}")
    os.makedirs(dest_dir, exist_ok=True)
    
    # We will generate 3 video files simulating a camera roll A001
    clips = [
        {"name": "A001C001_260712_R3X2.mov", "timecode": "10:14:05:00", "duration": "3"},
        {"name": "A001C002_260712_R3X2.mov", "timecode": "10:14:15:12", "duration": "4"},
        {"name": "A001C003_260712_R3X2.mov", "timecode": "10:15:02:18", "duration": "5"},
    ]
    
    for clip in clips:
        clip_path = os.path.join(dest_dir, clip["name"])
        print(f"Generating mock clip {clip['name']} with start TC {clip['timecode']}...")
        
        # ffmpeg command to generate dummy video with timecode metadata
        cmd = [
            "ffmpeg",
            "-y",
            "-f", "lavfi",
            "-i", f"testsrc=duration={clip['duration']}:size=640x360:rate=24",
            "-c:v", "libx264",
            "-pix_fmt", "yuv420p",
            "-timecode", clip["timecode"],
            clip_path
        ]
        
        try:
            # Run silently
            subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
            print(f"  Successfully created: {clip_path}")
        except FileNotFoundError:
            print("ERROR: 'ffmpeg' command not found. Please ensure ffmpeg is installed and added to your system PATH.", file=sys.stderr)
            sys.exit(1)
        except subprocess.CalledProcessError as e:
            print(f"ERROR: ffmpeg failed to generate clip {clip['name']}: {e}", file=sys.stderr)
            sys.exit(1)

    print("Mock camera card generated successfully.")

if __name__ == "__main__":
    # If a path is provided as argument, use it; otherwise create under the project directory
    target = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "test_card_A001")
    create_mock_card(target)
