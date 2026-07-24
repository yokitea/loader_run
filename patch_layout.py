import re

with open('frontend/src/App.jsx', 'r') as f:
    content = f.read()

# 1. Update defaults for proxyStructure and stillsStructure
content = content.replace(
    'const [proxyStructure, setProxyStructure] = useState(localStorage.getItem("proxyStructure") || "flat")',
    'const [proxyStructure, setProxyStructure] = useState(localStorage.getItem("proxyStructure") || "by_card")'
)
content = content.replace(
    'const [stillsStructure, setStillsStructure] = useState(localStorage.getItem("stillsStructure") || "flat")',
    'const [stillsStructure, setStillsStructure] = useState(localStorage.getItem("stillsStructure") || "by_card")'
)

# 2. Update handleTranscode to force 'by_card' when !renameProxy
content = content.replace(
    'proxy_structure: proxyStructure,',
    'proxy_structure: renameProxy ? proxyStructure : "by_card",'
)
content = content.replace(
    'stills_structure: stillsStructure,',
    'stills_structure: renameProxy ? stillsStructure : "by_card",'
)

# 3. Disable dropdowns in TRANSCODE tab if !renameProxy
content = content.replace(
    '<select value={proxyStructure} onChange={(e) => setProxyStructure(e.target.value)} style=',
    '<select value={proxyStructure} onChange={(e) => setProxyStructure(e.target.value)} disabled={!renameProxy} style='
)
content = content.replace(
    '<select value={stillsStructure} onChange={(e) => setStillsStructure(e.target.value)} style=',
    '<select value={stillsStructure} onChange={(e) => setStillsStructure(e.target.value)} disabled={!renameProxy} style='
)

# 4. PREPARATION Tab (activeTab === 4) changes
# Change title
content = content.replace('<h2>Clip Gallery ({clips.length} Clips)</h2>', '<h2>Clip Transcoded ({clips.length} Clips)</h2>')
# Rename FCP to NLE
content = content.replace('🎥 Send to FCP (XML)', '🎥 Send to NLE (XML)')
# Remove DaVinci Resolve button from activeTab === 4
davinci_btn = '<button className="btn btn-success" onClick={handleResolve} disabled={clips.length === 0}>🎥 Send to DaVinci Resolve</button>'
content = content.replace(davinci_btn, '')

# 5. Fix activeTab indexing for display blocks
content = content.replace(
    '<div style={{ display: activeTab === 4 ? \'block\' : \'none\', height: \'100%\' }}>',
    '<div style={{ display: activeTab === 5 ? \'block\' : \'none\', height: \'100%\' }}>'
)
content = content.replace(
    '<div style={{ display: activeTab === 5 ? \'block\' : \'none\', height: \'100%\' }}>',
    '<div style={{ display: activeTab === 6 ? \'block\' : \'none\', height: \'100%\' }}>'
)

# Add DaVinci Resolve button to SHOOT LIST tab (which is now activeTab 5)
shoot_list_buttons = '''              <div style={{ display: 'flex', gap: '0.5rem', marginBottom: '1rem', padding: '0.5rem', background: 'var(--panel-bg)', borderRadius: '8px' }}>
                <button className="btn btn-secondary" onClick={() => handleOpenReport('pdf')} style={{ flex: 1 }}>📄 Open PDF Native</button>
                <button className="btn btn-secondary" onClick={() => handleOpenReport('html_shoot')} style={{ flex: 1 }}>🌐 Open External View (Browser)</button>
                <button className="btn btn-success" onClick={() => openPicker('export_reports_dest')} style={{ flex: 1 }}>💾 Copy to Flashdisk/Drive</button>
              </div>'''

new_shoot_list_buttons = '''              <div style={{ display: 'flex', gap: '0.5rem', marginBottom: '1rem', padding: '0.5rem', background: 'var(--panel-bg)', borderRadius: '8px', flexWrap: 'wrap' }}>
                <button className="btn btn-secondary" onClick={() => handleOpenReport('pdf')} style={{ flex: 1 }}>📄 Open PDF Native</button>
                <button className="btn btn-secondary" onClick={() => handleOpenReport('html_shoot')} style={{ flex: 1 }}>🌐 Open External View (Browser)</button>
                <button className="btn btn-success" onClick={() => openPicker('export_reports_dest')} style={{ flex: 1 }}>💾 Copy to Flashdisk/Drive</button>
                <button className="btn btn-success" onClick={handleResolve} disabled={clips.length === 0} style={{ flex: 1 }}>🎥 Send to DaVinci Resolve</button>
              </div>'''

content = content.replace(shoot_list_buttons, new_shoot_list_buttons)

with open('frontend/src/App.jsx', 'w') as f:
    f.write(content)
print("App.jsx patched!")
