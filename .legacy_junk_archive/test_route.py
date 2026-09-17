import requests
url = "http://127.0.0.1:8000/api/workspace/L1ZvbHVtZXMva3J1cHVrL0FSUkkvVGFyZ2V0L0RpYWcvRElBTl9FcHMwMDc=/proxies/DIAN_FX3_001/DIAN_Scene_1/MOBILE1614_Final.mov"
r = requests.get(url)
print(r.status_code)
print(r.text)
