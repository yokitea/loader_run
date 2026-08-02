with open('frontend/src/components/Settings.jsx', 'r') as f:
    content = f.read()

# Add autoComplete="off" spellCheck="false" to all text inputs
content = content.replace('<input type="text"', '<input type="text" autoComplete="off" spellCheck="false"')

with open('frontend/src/components/Settings.jsx', 'w') as f:
    f.write(content)
