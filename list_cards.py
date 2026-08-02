import json

with open("/Volumes/krupuk/ARRI/Target/Diag/DIAN_Eps007/metadata.json", "r") as f:
    data = json.load(f)

for c in data.get("clips", []):
    print(f"Clip: {c['name']} | Card: {c.get('card', 'NONE')}")

