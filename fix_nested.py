import os
import shutil

project_dir = "/Volumes/krupuk/ARRI/Target/Diag/DIAN_Eps007"
folders = ["ingested_raw", "ingested_audio", "proxies", "stills"]

for f in folders:
    base = os.path.join(project_dir, f)
    if not os.path.exists(base): continue
    for card in os.listdir(base):
        card_dir = os.path.join(base, card)
        if not os.path.isdir(card_dir): continue
        for scene in os.listdir(card_dir):
            scene_dir = os.path.join(card_dir, scene)
            if not os.path.isdir(scene_dir): continue
            
            # Check for nested scene
            nested = os.path.join(scene_dir, scene)
            if os.path.isdir(nested):
                print(f"Fixing nested: {nested}")
                for item in os.listdir(nested):
                    src = os.path.join(nested, item)
                    dst = os.path.join(scene_dir, item)
                    # If duplicate (e.g. C0005_Final_Still_Log.jpg), delete the old "Final" ones
                    if "_Final_" in item:
                        print(f"  Deleting old _Final_ duplicate: {item}")
                        os.remove(src)
                        continue
                        
                    if not os.path.exists(dst):
                        shutil.move(src, dst)
                    else:
                        print(f"  Duplicate exists, removing {src}")
                        if os.path.isdir(src):
                            shutil.rmtree(src)
                        else:
                            os.remove(src)
                os.rmdir(nested)

