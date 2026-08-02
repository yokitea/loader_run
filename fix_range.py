import os
from fastapi import Request
from fastapi.responses import Response

def range_requests_response(request: Request, file_path: str, content_type: str):
    file_size = os.stat(file_path).st_size
    range_header = request.headers.get("range", 0)
    
    if range_header:
        byte1, byte2 = 0, None
        match = range_header.replace("bytes=", "").split("-")
        if match[0]:
            byte1 = int(match[0])
        if len(match) > 1 and match[1]:
            byte2 = int(match[1])
            
        byte2 = byte2 if byte2 is not None else file_size - 1
        length = byte2 - byte1 + 1
        
        with open(file_path, "rb") as f:
            f.seek(byte1)
            data = f.read(length)
            
        headers = {
            "Content-Range": f"bytes {byte1}-{byte2}/{file_size}",
            "Accept-Ranges": "bytes",
            "Content-Length": str(length),
            "Content-Type": content_type,
        }
        return Response(data, status_code=206, headers=headers)
        
    else:
        with open(file_path, "rb") as f:
            data = f.read()
        headers = {
            "Accept-Ranges": "bytes",
            "Content-Length": str(file_size),
            "Content-Type": content_type,
        }
        return Response(data, status_code=200, headers=headers)
