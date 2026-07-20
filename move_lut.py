with open("frontend/src/App.jsx", "r") as f:
    content = f.read()

lut_block = """            <div className="form-group">
              <label>
                3D LUT 1 (.cube) 
                {projectType === 'series' ? 
                  <span style={{ color: 'var(--danger)', marginLeft: '0.5rem', fontWeight: 'bold' }}>(REQUIRED FOR SERIES)</span> : 
                  <span style={{ color: 'var(--text-muted)', marginLeft: '0.5rem' }}>(Optional)</span>
                }
              </label>
              <div className="input-row">
                <input type="text" value={lutDir} onChange={(e) => setLutDir(e.target.value)} placeholder="Select or type LUT path..." />
                <button className="btn btn-secondary" onClick={() => openPicker('lut')}>Browse</button>
              </div>
            </div>
            <div className="form-group">
              <label>Compare 3D LUT 2 (.cube) (Optional)</label>
              <div className="input-row">
                <input type="text" value={lut2Dir} onChange={(e) => setLut2Dir(e.target.value)} placeholder="Select secondary LUT for comparison..." />
                <button className="btn btn-secondary" onClick={() => openPicker('lut2')}>Browse</button>
              </div>
            </div>"""

if lut_block in content:
    content = content.replace(lut_block, "")
    
    # Let's insert it before the Transcode button
    transcode_btn_block = """              <div style={{ display: 'flex', gap: '1rem', flexWrap: 'wrap' }}>
                <button className="btn btn-secondary" onClick={handleTranscode} disabled={progressState?.status === 'running' || clips.length === 0}>🔄 Transcode & Stills</button>
              </div>"""
              
    if transcode_btn_block in content:
        content = content.replace(transcode_btn_block, lut_block + "\n" + transcode_btn_block)
        with open("frontend/src/App.jsx", "w") as f:
            f.write(content)
        print("LUT block moved successfully.")
    else:
        print("Transcode button block not found.")
else:
    print("LUT block not found.")
