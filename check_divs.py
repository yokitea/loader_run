import re
with open('frontend/src/App.jsx', 'r') as f:
    lines = f.readlines()

nesting = 0
for i, line in enumerate(lines):
    opens = line.count("<div")
    closes = line.count("</div")
    if opens > closes:
        nesting += opens - closes
        print(f"Line {i+1}: +{opens-closes} -> {nesting}")
    elif closes > opens:
        nesting -= closes - opens
        print(f"Line {i+1}: -{closes-opens} -> {nesting}")
