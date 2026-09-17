with open('api/main.py', 'r') as f:
    content = f.read()

content = content.replace(
    'proxy_structure: str = "flat", stills_structure: str = "flat"',
    'proxy_structure: str = "by_card", stills_structure: str = "by_card"'
)

with open('api/main.py', 'w') as f:
    f.write(content)
