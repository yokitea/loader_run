import os
import sys
import json
import urllib.request
import urllib.error

TOKEN = os.environ.get("GITHUB_TOKEN")
if not TOKEN:
    print("Error: GITHUB_TOKEN environment variable is not set.")
    sys.exit(1)
REPO = "yokitea/loader_run"
TAG = "v1.0.0-beta"
NAME = "LoaderFlow Beta 1"
BODY = """# 🎬 LoaderFlow (Beta 1)

**LoaderFlow** is a powerful Desktop Assistant & NLE Connector built for DITs and Loaders to automate the ingest, transcoding, and metadata workflow directly into DaVinci Resolve.

### ✨ What's New in Beta 1
* **Seamless Ingest Workflow:** Offload footage securely using MD5 checksum validation.
* **Auto Transcoding Engine:** Generate proxy files and stills automatically utilizing FFmpeg.
* **Direct DaVinci Resolve Integration:** One-click "Send to DaVinci Resolve" to automatically build bins, import proxies, and assemble rough-cut timelines directly into your Resolve project (powered by built-in Python 3.11).
* **Automated Reporting:** Generates comprehensive PDF and HTML Shoot List Reports on the fly.
* **Portable:** Zero-install required! FFmpeg and Python are bundled straight into the `.exe`.

### ⚠️ Important Notes
* **30-Day Trial:** This Beta 1 release has a built-in 30-day timebomb starting from the first run.
* **DaVinci Resolve Setup:** Ensure DaVinci Resolve Studio (or Free depending on scripting support) is running in the background with "Local" network scripting enabled under Preferences > General.
"""

def create_release():
    url = f"https://api.github.com/repos/{REPO}/releases"
    headers = {
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {TOKEN}",
        "X-GitHub-Api-Version": "2022-11-28",
        "Content-Type": "application/json"
    }
    data = json.dumps({
        "tag_name": TAG,
        "target_commitish": "main",
        "name": NAME,
        "body": BODY,
        "draft": False,
        "prerelease": True,
        "generate_release_notes": False
    }).encode("utf-8")
    
    req = urllib.request.Request(url, data=data, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req) as response:
            res_data = json.loads(response.read().decode("utf-8"))
            print(f"Release created! ID: {res_data['id']}")
            return res_data['id']
    except urllib.error.HTTPError as e:
        if e.code == 422:
            print("Release tag already exists. Fetching existing release ID...")
            get_url = f"https://api.github.com/repos/{REPO}/releases/tags/{TAG}"
            get_req = urllib.request.Request(get_url, headers={
                "Accept": "application/vnd.github+json",
                "Authorization": f"Bearer {TOKEN}",
                "X-GitHub-Api-Version": "2022-11-28"
            })
            with urllib.request.urlopen(get_req) as get_response:
                res_data = json.loads(get_response.read().decode("utf-8"))
                return res_data['id']
        else:
            print(f"Failed to create release: {e.code} {e.reason}")
            print(e.read().decode("utf-8"))
            sys.exit(1)

def upload_asset(release_id, file_path, asset_name):
    # First get existing assets and delete if exists
    list_url = f"https://api.github.com/repos/{REPO}/releases/{release_id}/assets"
    list_req = urllib.request.Request(list_url, headers={
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {TOKEN}",
        "X-GitHub-Api-Version": "2022-11-28"
    })
    try:
        with urllib.request.urlopen(list_req) as response:
            assets = json.loads(response.read().decode("utf-8"))
            for asset in assets:
                if asset["name"] == asset_name:
                    print(f"Asset {asset_name} already exists. Deleting...")
                    del_url = f"https://api.github.com/repos/{REPO}/releases/assets/{asset['id']}"
                    del_req = urllib.request.Request(del_url, headers={
                        "Accept": "application/vnd.github+json",
                        "Authorization": f"Bearer {TOKEN}",
                        "X-GitHub-Api-Version": "2022-11-28"
                    }, method="DELETE")
                    urllib.request.urlopen(del_req)
    except Exception as e:
        print("Failed to check existing assets:", e)

    url = f"https://uploads.github.com/repos/{REPO}/releases/{release_id}/assets?name={asset_name}"
    file_size = os.path.getsize(file_path)
    
    headers = {
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {TOKEN}",
        "X-GitHub-Api-Version": "2022-11-28",
        "Content-Type": "application/octet-stream",
        "Content-Length": str(file_size)
    }
    
    print(f"Uploading {asset_name} ({file_size / (1024*1024):.2f} MB)...")
    
    with open(file_path, "rb") as f:
        req = urllib.request.Request(url, data=f, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req) as response:
                print("Upload successful!")
        except urllib.error.HTTPError as e:
            print(f"Failed to upload asset: {e.code} {e.reason}")
            print(e.read().decode("utf-8"))
            sys.exit(1)

if __name__ == "__main__":
    exe_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "dist", "LoaderFlow.exe")
    if not os.path.exists(exe_path):
        print(f"Error: Could not find {exe_path}")
        sys.exit(1)
        
    release_id = create_release()
    upload_asset(release_id, exe_path, "LoaderFlow.exe")
    print("\nDone! Release is live.")
