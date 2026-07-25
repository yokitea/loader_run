import os
import re

def force_legacy():
    html_path = 'frontend/dist/index.html'
    if not os.path.exists(html_path):
        print("index.html not found!")
        return

    with open(html_path, 'r', encoding='utf-8') as f:
        html = f.read()

    # 1. Remove all <script type="module" ...> ... </script>
    # Note: re.sub with DOTALL for multiline if needed
    html = re.sub(r'<script type="module".*?</script>', '', html, flags=re.DOTALL | re.IGNORECASE)

    # 2. Remove all <link rel="modulepreload" ...>
    html = re.sub(r'<link rel="modulepreload"[^>]*>', '', html, flags=re.IGNORECASE)

    # 3. Remove the safari 10 nomodule fix script which is inline and has no src
    html = re.sub(r'<script nomodule[^>]*>!function.*?</script>', '', html, flags=re.DOTALL | re.IGNORECASE)

    # 4. Convert remaining <script nomodule ...> to regular <script ...>
    html = html.replace(' nomodule', '')
    html = html.replace(' crossorigin', '')

    with open(html_path, 'w', encoding='utf-8') as f:
        f.write(html)
    
    print("Successfully forced legacy mode in index.html!")

if __name__ == '__main__':
    force_legacy()
