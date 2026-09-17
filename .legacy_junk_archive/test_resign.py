import subprocess
print("Resigning app...")
subprocess.run(["codesign", "--force", "--deep", "--entitlements", "entitlements.plist", "--sign", "-", "dist/LoaderFlow.app"], check=True)
