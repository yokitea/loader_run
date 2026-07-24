import re

with open('frontend/src/App.jsx', 'r') as f:
    content = f.read()

# For activeTab === 5 (SHOOT LIST)
old_tab_5_buttons = '''              <div style={{ display: 'flex', gap: '0.5rem', marginBottom: '1rem', padding: '0.5rem', background: 'var(--panel-bg)', borderRadius: '8px', flexWrap: 'wrap' }}>
                <button className="btn btn-secondary" onClick={() => handleOpenReport('pdf')} style={{ flex: 1 }}>📄 Open PDF Native</button>
                <button className="btn btn-secondary" onClick={() => handleOpenReport('html_shoot')} style={{ flex: 1 }}>🌐 Open External View (Browser)</button>
                <button className="btn btn-success" onClick={() => openPicker('export_reports_dest')} style={{ flex: 1 }}>💾 Copy to Flashdisk/Drive</button>
                <button className="btn btn-secondary" onClick={() => openPicker('fcp_export')} style={{ flex: 1, borderColor: '#E86A25', color: '#E86A25' }}>🎥 Send to NLE (XML)</button>
                <button className="btn btn-success" onClick={handleResolve} disabled={clips.length === 0} style={{ flex: 1 }}>🎥 Send to DaVinci Resolve</button>
              </div>'''

new_tab_5_buttons = '''              <div style={{ display: 'flex', gap: '0.5rem', marginBottom: '1rem', padding: '0.5rem', background: 'var(--panel-bg)', borderRadius: '8px', flexWrap: 'wrap' }}>
                <button className="btn btn-secondary" onClick={() => handleOpenReport('pdf')} style={{ flex: 1 }}>📄 Open PDF Native</button>
                <button className="btn btn-secondary" onClick={() => handleOpenReport('html_shoot')} style={{ flex: 1 }}>🌐 Open External View (Browser)</button>
                <button className="btn btn-success" onClick={() => openPicker('export_reports_dest')} style={{ flex: 1 }}>💾 Copy to Flashdisk/Drive</button>
                <button className="btn btn-success" onClick={() => alert("Fitur Share Online to GDrive sedang dalam pengembangan.")} style={{ flex: 1 }}>☁️ Share Online to GDrive</button>
                <button className="btn btn-secondary" onClick={() => openPicker('fcp_export')} style={{ flex: 1, borderColor: '#E86A25', color: '#E86A25' }}>🎥 Send to NLE (XML)</button>
                <button className="btn btn-success" onClick={handleResolve} disabled={clips.length === 0} style={{ flex: 1 }}>🎥 Send to DaVinci Resolve</button>
              </div>'''

content = content.replace(old_tab_5_buttons, new_tab_5_buttons)

# For activeTab === 6 (GALERY)
old_tab_6_buttons = '''              <div style={{ display: 'flex', gap: '0.5rem', marginBottom: '1rem', padding: '0.5rem', background: 'var(--panel-bg)', borderRadius: '8px' }}>
                <button className="btn btn-secondary" onClick={() => handleOpenReport('pdf')} style={{ flex: 1 }}>📄 Open PDF Native</button>
                <button className="btn btn-secondary" onClick={() => handleOpenReport('html_gallery')} style={{ flex: 1 }}>🌐 Open External View (Browser)</button>
                <button className="btn btn-success" onClick={() => openPicker('export_reports_dest')} style={{ flex: 1 }}>💾 Copy to Flashdisk/Drive</button>
              </div>'''

new_tab_6_buttons = '''              <div style={{ display: 'flex', gap: '0.5rem', marginBottom: '1rem', padding: '0.5rem', background: 'var(--panel-bg)', borderRadius: '8px' }}>
                <button className="btn btn-secondary" onClick={() => handleOpenReport('html_gallery')} style={{ flex: 1 }}>🌐 Open External View (Browser)</button>
              </div>'''

content = content.replace(old_tab_6_buttons, new_tab_6_buttons)

with open('frontend/src/App.jsx', 'w') as f:
    f.write(content)

print("Patched.")
