import re

with open('api/main.py', 'r') as f:
    code = f.read()

# Add lock at top
if 'import threading' not in code:
    code = code.replace('import json', 'import json\nimport threading\n\nmetadata_lock = threading.Lock()\n')
else:
    if 'metadata_lock = threading.Lock()' not in code:
        code = code.replace('import threading', 'import threading\n\nmetadata_lock = threading.Lock()\n')

with open('api/main.py', 'w') as f:
    f.write(code)
