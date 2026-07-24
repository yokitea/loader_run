with open('frontend/src/App.jsx', 'r') as f:
    lines = f.readlines()

for i, line in enumerate(lines):
    if 'shoot_list_report.html' in line:
        # Go up 10 lines to find the block
        for j in range(i, i-15, -1):
            if '<div style={{ display: activeTab ===' in lines[j]:
                lines[j] = '        <div style={{ display: activeTab === 5 ? \'block\' : \'none\', height: \'100%\' }}>\n'
                break
    elif 'gallery_report.html' in line:
        for j in range(i, i-15, -1):
            if '<div style={{ display: activeTab ===' in lines[j]:
                lines[j] = '        <div style={{ display: activeTab === 6 ? \'block\' : \'none\', height: \'100%\' }}>\n'
                break

with open('frontend/src/App.jsx', 'w') as f:
    f.writelines(lines)
