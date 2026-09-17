with open("frontend/src/App.jsx", "r") as f:
    content = f.read()

# Add states
old_states = """  const [thermalSafe, setThermalSafe] = useState(true)"""
new_states = """  const [thermalSafe, setThermalSafe] = useState(true)
  const [proxyStructure, setProxyStructure] = useState(localStorage.getItem("proxyStructure") || "flat")
  const [stillsStructure, setStillsStructure] = useState(localStorage.getItem("stillsStructure") || "flat")"""
content = content.replace(old_states, new_states)

old_effect = """localStorage.setItem("ingestType", ingestType)"""
new_effect = """localStorage.setItem("ingestType", ingestType)
    localStorage.setItem("proxyStructure", proxyStructure)
    localStorage.setItem("stillsStructure", stillsStructure)"""
content = content.replace(old_effect, new_effect)

# Update payload in handleTranscode
old_payload = """        location: location,
        thermal_safe: thermalSafe
      })"""
new_payload = """        location: location,
        thermal_safe: thermalSafe,
        proxy_structure: proxyStructure,
        stills_structure: stillsStructure
      })"""
content = content.replace(old_payload, new_payload)

# Add structure selects in UI
old_ui = """              <div style={{ display: 'flex', gap: '1.5rem', marginBottom: '1.5rem', color: 'var(--text-muted)', fontSize: '0.875rem', flexWrap: 'wrap' }}>
                <label style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', cursor: 'pointer' }}>"""
new_ui = """              <div style={{ display: 'flex', gap: '1.5rem', marginBottom: '1.5rem', color: 'var(--text-muted)', fontSize: '0.875rem', flexWrap: 'wrap' }}>
                <label style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', cursor: 'pointer' }}>
                  Proxy Structure:
                  <select value={proxyStructure} onChange={(e) => setProxyStructure(e.target.value)} style={{ padding: '0.35rem', width: 'auto', background: 'rgba(15, 23, 42, 0.5)', border: '1px solid var(--border-color)', color: 'var(--text-main)', borderRadius: '4px' }}>
                    <option value="flat">Flat (1 folder)</option>
                    <option value="by_card">By Card (e.g. Card_A/)</option>
                    <option value="by_scene_take">By Scene & Take (Smart Symlink)</option>
                  </select>
                </label>
                <label style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', cursor: 'pointer' }}>
                  Stills Structure:
                  <select value={stillsStructure} onChange={(e) => setStillsStructure(e.target.value)} style={{ padding: '0.35rem', width: 'auto', background: 'rgba(15, 23, 42, 0.5)', border: '1px solid var(--border-color)', color: 'var(--text-main)', borderRadius: '4px' }}>
                    <option value="flat">Flat (1 folder)</option>
                    <option value="by_card">By Card (e.g. Card_A/)</option>
                    <option value="by_scene_take">By Scene & Take</option>
                  </select>
                </label>
              </div>
              <div style={{ display: 'flex', gap: '1.5rem', marginBottom: '1.5rem', color: 'var(--text-muted)', fontSize: '0.875rem', flexWrap: 'wrap' }}>
                <label style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', cursor: 'pointer' }}>"""
content = content.replace(old_ui, new_ui)

# Add Preview button in clip gallery
# We'll add the handlePreview function first
preview_func = """
  const handlePreview = async (clipPath) => {
    if (!clipPath) return;
    try {
      const res = await fetch('http://127.0.0.1:8000/api/preview', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ clip_path: clipPath, mode: 'fullscreen' })
      });
      if (!res.ok) {
        const data = await res.json();
        alert("Preview error: " + (data.detail || "Unknown"));
      }
    } catch (e) {
      console.error(e);
    }
  }

  const renderStatus = (rating) => {"""
content = content.replace("  const renderStatus = (rating) => {", preview_func)

old_clip_card = """                  <div className="clip-info">
                    <div className="clip-name">
                      {renderStatus(clip.rating)}
                      {clip.name}
                    </div>"""
new_clip_card = """                  <div className="clip-info">
                    <div className="clip-name" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                      <div>
                        {renderStatus(clip.rating)}
                        {clip.name}
                      </div>
                      {(clip.proxy_path || clip.proxy_path_symlink) && (
                        <button className="btn btn-secondary" style={{ padding: '0.2rem 0.5rem', fontSize: '0.75rem', marginLeft: '0.5rem' }} onClick={() => handlePreview(clip.proxy_path_symlink || clip.proxy_path)}>🖥️ Preview</button>
                      )}
                    </div>"""
content = content.replace(old_clip_card, new_clip_card)

with open("frontend/src/App.jsx", "w") as f:
    f.write(content)

print("Frontend patched.")
