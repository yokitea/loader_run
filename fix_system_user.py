import re
with open('api/main.py', 'r') as f:
    code = f.read()

code = code.replace('@app.get("/api/os_user")', '@app.get("/api/get-system-user")')

with open('api/main.py', 'w') as f:
    f.write(code)

with open('frontend/src/App.jsx', 'r') as f:
    app_code = f.read()

# Replace the relative fetch with the absolute one for production DMG
app_code = app_code.replace("fetch('/api/get-system-user')", "fetch('http://127.0.0.1:8000/api/get-system-user')")
app_code = app_code.replace("fetch('/api/trial-status')", "fetch('http://127.0.0.1:8000/api/trial-status')")

with open('frontend/src/App.jsx', 'w') as f:
    f.write(app_code)
