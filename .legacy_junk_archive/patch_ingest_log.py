import re

with open('api/main.py', 'r') as f:
    code = f.read()

old_cb = """                    if phase in ["copying", "verifying", "hashing"]:
                        p = base_percent + ((sub_progress / 100.0) * 0.9 * percent_per_file)
                        if phase == "copying": desc = f"[{src_index+1}/{total_srcs}] Copying {filename} ({current}/{total})"
                        elif phase == "hashing": desc = f"[{src_index+1}/{total_srcs}] Hashing {filename} ({current}/{total})"
                        else: desc = f"[{src_index+1}/{total_srcs}] Verifying {filename} ({current}/{total})"
                    else:
                        p = base_percent + percent_per_file
                        desc = f"[{src_index+1}/{total_srcs}] Analyzing {filename} ({current}/{total})"
                    
                    overall_p = (src_index * (100/total_srcs)) + (p / total_srcs)
                    job_progress[job_id]["destinations"][dest] = {"status": "running", "progress": overall_p, "description": desc}"""

new_cb = """                    if phase == "verified_log":
                        if "ingest_log" not in job_progress[job_id]["destinations"][dest]:
                            job_progress[job_id]["destinations"][dest]["ingest_log"] = []
                        job_progress[job_id]["destinations"][dest]["ingest_log"].append({
                            "file": filename,
                            "checksum": sub_progress
                        })
                        return

                    if phase in ["copying", "verifying", "hashing"]:
                        p = base_percent + ((sub_progress / 100.0) * 0.9 * percent_per_file)
                        if phase == "copying": desc = f"[{src_index+1}/{total_srcs}] Copying {filename} ({current}/{total})"
                        elif phase == "hashing": desc = f"[{src_index+1}/{total_srcs}] Hashing {filename} ({current}/{total})"
                        else: desc = f"[{src_index+1}/{total_srcs}] Verifying {filename} ({current}/{total})"
                    else:
                        p = base_percent + percent_per_file
                        desc = f"[{src_index+1}/{total_srcs}] Analyzing {filename} ({current}/{total})"
                    
                    overall_p = (src_index * (100/total_srcs)) + (p / total_srcs)
                    job_progress[job_id]["destinations"][dest]["status"] = "running"
                    job_progress[job_id]["destinations"][dest]["progress"] = overall_p
                    job_progress[job_id]["destinations"][dest]["description"] = desc"""

new_code = code.replace(old_cb, new_cb)
if new_code != code:
    with open('api/main.py', 'w') as f:
        f.write(new_code)
    print("Patched ingest_log in api/main.py")
else:
    print("Failed to patch ingest_log in api/main.py")

