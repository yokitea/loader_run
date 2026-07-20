import os, sys

target = '/Volumes/krupuk/loader_run/cli/transcoder.py'
with open(target, 'r') as f:
    code = f.read()

# Replace Attempt 2 block
old_block = """    if lut_filter:
        cmd_lut_only = base_cmd + ["-vf", lut_filter] + quality_args + [still_path]
        try:
            subprocess.run(cmd_lut_only, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
            print(f"Note: Applied LUT without text overlay (drawtext filter unavailable).", file=sys.stderr)
            return still_path
        except (subprocess.CalledProcessError, FileNotFoundError):
            pass"""

new_block = """    if lut_filter:
        cmd_lut_only = base_cmd + ["-vf", lut_filter] + quality_args + [still_path]
        try:
            subprocess.run(cmd_lut_only, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, check=True)
            print(f"Note: Applied LUT without text overlay (drawtext filter unavailable).", file=sys.stderr)
            return still_path
        except subprocess.CalledProcessError as e:
            print(f"ERROR in Attempt 2: {e.stdout}", file=sys.stderr)
        except FileNotFoundError as e:
            print(f"ERROR in Attempt 2: {e}", file=sys.stderr)"""

if old_block in code:
    code = code.replace(old_block, new_block)
    with open(target, 'w') as f:
        f.write(code)
    print("Modified transcoder.py")
else:
    print("Block not found!")
