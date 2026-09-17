with open('api/main.py', 'r') as f:
    code = f.read()

target = 'app = FastAPI(title="LoaderFlow API")\n'
replacement = 'app = FastAPI(title="LoaderFlow API")\nmetadata_lock = threading.Lock()\n'

new_code = code.replace(target, replacement)
if new_code != code:
    with open('api/main.py', 'w') as f:
        f.write(new_code)
    print("Patched metadata_lock in api/main.py")
else:
    print("Failed to patch metadata_lock")
