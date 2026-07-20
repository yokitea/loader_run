import re

with open("api/main.py", "r") as f:
    content = f.read()

def replace_between(text, start_str, end_str, replacement):
    start_idx = text.find(start_str)
    if start_idx == -1: return text
    end_idx = text.find(end_str, start_idx)
    if end_idx == -1: return text
    return text[:start_idx] + replacement + text[end_idx:]

ffmpeg_body_old_start = """        if engine == "ffmpeg":
            for idx, c in enumerate(clips):
                clip_name = c["name"]
                proxy_basename = generate_proxy_filename(c, rename_proxy)
                proxy_path = os.path.join(proxy_dir, f"{proxy_basename}.mov")
                still_path = os.path.join(stills_dir, f"{proxy_basename}_Still.jpg")"""
                
ffmpeg_body_new = """        if engine == "ffmpeg":
            for idx, c in enumerate(clips):
                clip_name = c["name"]
                proxy_basename = generate_proxy_filename(c, rename_proxy)
                
                # Structure Logic
                card = c.get("card", "")
                if not card:
                    ingested_path = c.get("ingested_path", "")
                    if ingested_path:
                        card = os.path.basename(os.path.dirname(ingested_path))
                    else:
                        card = "Unknown_Card"
                        
                scene = str(c.get("scene", "")).replace("/", "-").replace("\\\\", "-") or "No_Scene"
                take = str(c.get("take", "")).replace("/", "-").replace("\\\\", "-") or "No_Take"
                
                if proxy_structure == "by_card":
                    clip_proxy_dir = os.path.join(proxy_dir, card)
                    os.makedirs(clip_proxy_dir, exist_ok=True)
                    proxy_path = os.path.join(clip_proxy_dir, f"{proxy_basename}.mov")
                    symlink_path = None
                elif proxy_structure == "by_scene_take":
                    clip_proxy_dir_actual = os.path.join(proxy_dir, card)
                    clip_proxy_dir_scene = os.path.join(proxy_dir, f"Scene_{scene}", f"Take_{take}")
                    os.makedirs(clip_proxy_dir_actual, exist_ok=True)
                    os.makedirs(clip_proxy_dir_scene, exist_ok=True)
                    proxy_path = os.path.join(clip_proxy_dir_actual, f"{proxy_basename}.mov")
                    symlink_path = os.path.join(clip_proxy_dir_scene, f"{proxy_basename}.mov")
                else:
                    clip_proxy_dir = proxy_dir
                    proxy_path = os.path.join(clip_proxy_dir, f"{proxy_basename}.mov")
                    symlink_path = None
                    
                if stills_structure == "by_card":
                    still_base_path = os.path.join(stills_dir, card)
                elif stills_structure == "by_scene_take":
                    still_base_path = os.path.join(stills_dir, f"Scene_{scene}", f"Take_{take}")
                else:
                    still_base_path = stills_dir
                os.makedirs(still_base_path, exist_ok=True)
                
                still_path = os.path.join(still_base_path, f"{proxy_basename}_Still.jpg")"""
                
content = content.replace(ffmpeg_body_old_start, ffmpeg_body_new)

symlink_inject = """                if success:
                    c["proxy_path"] = proxy_path"""
symlink_inject_new = """                if success:
                    c["proxy_path"] = proxy_path
                    if symlink_path and not os.path.exists(symlink_path):
                        try:
                            os.symlink(proxy_path, symlink_path)
                            c["proxy_path_symlink"] = symlink_path
                        except Exception as e:
                            print(f"Warning: Failed to create symlink: {e}")"""
content = content.replace(symlink_inject, symlink_inject_new)

# For Resolve engine stills
resolve_body_old = """            # After render, grab stills using ffmpeg for the generated proxies
            for idx, c in enumerate(clips):
                clip_name = c["name"]
                proxy_basename = generate_proxy_filename(c, rename_proxy)
                proxy_path = os.path.join(proxy_dir, f"{proxy_basename}.mov")
                still_path = os.path.join(stills_dir, f"{proxy_basename}_Still.jpg")"""

resolve_body_new = """            # After render, grab stills using ffmpeg for the generated proxies
            for idx, c in enumerate(clips):
                clip_name = c["name"]
                proxy_basename = generate_proxy_filename(c, rename_proxy)
                
                card = c.get("card", "")
                if not card:
                    ingested_path = c.get("ingested_path", "")
                    if ingested_path:
                        card = os.path.basename(os.path.dirname(ingested_path))
                    else:
                        card = "Unknown_Card"
                        
                scene = str(c.get("scene", "")).replace("/", "-").replace("\\\\", "-") or "No_Scene"
                take = str(c.get("take", "")).replace("/", "-").replace("\\\\", "-") or "No_Take"
                
                flat_proxy_path = os.path.join(proxy_dir, f"{proxy_basename}.mov")
                
                if proxy_structure == "by_card":
                    clip_proxy_dir = os.path.join(proxy_dir, card)
                    os.makedirs(clip_proxy_dir, exist_ok=True)
                    proxy_path = os.path.join(clip_proxy_dir, f"{proxy_basename}.mov")
                    symlink_path = None
                elif proxy_structure == "by_scene_take":
                    clip_proxy_dir_actual = os.path.join(proxy_dir, card)
                    clip_proxy_dir_scene = os.path.join(proxy_dir, f"Scene_{scene}", f"Take_{take}")
                    os.makedirs(clip_proxy_dir_actual, exist_ok=True)
                    os.makedirs(clip_proxy_dir_scene, exist_ok=True)
                    proxy_path = os.path.join(clip_proxy_dir_actual, f"{proxy_basename}.mov")
                    symlink_path = os.path.join(clip_proxy_dir_scene, f"{proxy_basename}.mov")
                else:
                    clip_proxy_dir = proxy_dir
                    proxy_path = flat_proxy_path
                    symlink_path = None
                    
                if os.path.exists(flat_proxy_path) and flat_proxy_path != proxy_path:
                    try:
                        os.rename(flat_proxy_path, proxy_path)
                    except Exception:
                        proxy_path = flat_proxy_path
                        
                if symlink_path and os.path.exists(proxy_path) and not os.path.exists(symlink_path):
                    try:
                        os.symlink(proxy_path, symlink_path)
                        c["proxy_path_symlink"] = symlink_path
                    except Exception as e:
                        print(f"Warning: Failed to create symlink: {e}")
                        
                if stills_structure == "by_card":
                    still_base_path = os.path.join(stills_dir, card)
                elif stills_structure == "by_scene_take":
                    still_base_path = os.path.join(stills_dir, f"Scene_{scene}", f"Take_{take}")
                else:
                    still_base_path = stills_dir
                os.makedirs(still_base_path, exist_ok=True)"""

content = content.replace(resolve_body_old, resolve_body_new)

# Fix still_path references replacing stills_dir to still_base_path
content = content.replace("log_path = os.path.join(stills_dir, f\"{proxy_basename}_Still.jpg\")", "log_path = os.path.join(still_base_path, f\"{proxy_basename}_Still.jpg\")")

with open("api/main.py", "w") as f:
    f.write(content)
print("Body logic patched.")
