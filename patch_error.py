import re
with open('api/main.py', 'r') as f:
    code = f.read()

# Modify the catch block in run_ingest to print traceback
new_code = code.replace("""    except Exception as e:
        for d in dest_dirs:
            job_progress[job_id]["destinations"][d] = {"status": "error", "progress": 0, "description": str(e)}""", 
"""    except Exception as e:
        import traceback
        traceback.print_exc()
        for d in dest_dirs:
            job_progress[job_id]["destinations"][d] = {"status": "error", "progress": 0, "description": str(e)}""")

if new_code != code:
    with open('api/main.py', 'w') as f:
        f.write(new_code)
    print("Patched api/main.py to print traceback")
else:
    print("Could not patch api/main.py")
