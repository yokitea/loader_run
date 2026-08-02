with open('api/main.py', 'r') as f:
    code = f.read()

new_endpoint = """
import getpass
@app.get("/api/os_user")
def get_os_user():
    try:
        return {"username": getpass.getuser()}
    except Exception:
        return {"username": "Unknown"}
"""

if "@app.get(\"/api/fs/list\")" in code:
    code = code.replace('@app.get("/api/fs/list")', new_endpoint + '\n@app.get("/api/fs/list")')

with open('api/main.py', 'w') as f:
    f.write(code)
