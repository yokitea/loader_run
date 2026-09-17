import re

with open('api/main.py', 'r') as f:
    code = f.read()

# 1. Add lock definition if missing
if 'metadata_lock = threading.Lock()' not in code:
    code = code.replace('import json\n', 'import json\nimport threading\n\nmetadata_lock = threading.Lock()\n')

# 2. Add shoot_date to TagRequest
if 'shoot_date: Optional[str] = None' not in code.split('class TagRequest')[1].split('class ')[0]:
    code = code.replace('    is_ot: Optional[bool] = None\n', '    is_ot: Optional[bool] = None\n    shoot_date: Optional[str] = None\n')

# 3. Add shoot_date handling in update_tag
if 'req.shoot_date is not None' not in code:
    code = code.replace('if req.is_ot is not None: c["is_ot"] = req.is_ot', 'if req.is_ot is not None: c["is_ot"] = req.is_ot\n            if req.shoot_date is not None: c["shoot_date"] = req.shoot_date')

with open('api/main.py', 'w') as f:
    f.write(code)
