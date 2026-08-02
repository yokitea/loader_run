import os
import glob
import re

def process_file(filepath):
    with open(filepath, 'r') as f:
        content = f.read()

    # We want to find <input ... > or <input ... />
    # But since regex on HTML is tricky, we can just look for '<input '
    # and inject our attributes right after it, if not already there.
    # However, let's just do a simpler string replacement for common patterns.
    # We will use regex to find <input ...
    
    def replacer(match):
        tag_content = match.group(0)
        # Skip radio and checkboxes
        if 'type="radio"' in tag_content or 'type="checkbox"' in tag_content:
            return tag_content
        # Skip if already has autoComplete
        if 'autoComplete=' in tag_content:
            return tag_content
            
        return tag_content.replace('<input', '<input autoComplete="off" spellCheck="false"')

    new_content = re.sub(r'<input\b[^>]*>', replacer, content)
    
    if new_content != content:
        with open(filepath, 'w') as f:
            f.write(new_content)
        print(f"Updated {filepath}")

for root, _, files in os.walk('frontend/src'):
    for file in files:
        if file.endswith('.jsx'):
            process_file(os.path.join(root, file))

