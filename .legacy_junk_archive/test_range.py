import requests

url = "http://127.0.0.1:8000/api/file?path=/Volumes/krupuk/ARRI/Target/Diag/DIAN_Eps007/proxies/DIAN_DIAN_CAM_A/DIAN_Scene_1/C0005_Final.mov"
headers = {"Range": "bytes=0-1"}
response = requests.get(url, headers=headers)
print(response.status_code)
print(response.headers.get("Accept-Ranges"))
print(response.headers.get("Content-Range"))
print(len(response.content))
