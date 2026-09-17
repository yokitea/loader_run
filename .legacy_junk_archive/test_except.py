from fastapi import HTTPException

try:
    raise HTTPException(status_code=404, detail="File not found")
except Exception as e:
    print("Caught:", str(e))
