with open("frontend/src/App.jsx", "r") as f:
    content = f.read()

engine_block = """            <div className="form-group">
              <label>Transcode Engine</label>
              <div className="input-row" style={{ gap: '1.5rem', color: 'var(--text-muted)' }}>
                <label style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', cursor: 'pointer' }}>
                  <input type="radio" name="engine" value="ffmpeg" checked={engine === 'ffmpeg'} onChange={() => setEngine('ffmpeg')} />
                  FFmpeg (Fast, Standard)
                </label>
                <label style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', cursor: 'pointer' }}>
                  <input type="radio" name="engine" value="resolve" checked={engine === 'resolve'} onChange={() => setEngine('resolve')} />
                  DaVinci Resolve (All RAW Formats)
                </label>
              </div>
            </div>"""

if engine_block in content:
    content = content.replace(engine_block, "")
    
    # insert before the Transcode button
    transcode_btn_block = """              <div style={{ display: 'flex', gap: '1rem', flexWrap: 'wrap' }}>
                <button className="btn btn-secondary" onClick={handleTranscode} disabled={progressState?.status === 'running' || clips.length === 0}>🔄 Transcode & Stills</button>
              </div>"""
              
    if transcode_btn_block in content:
        content = content.replace(transcode_btn_block, engine_block + "\n" + transcode_btn_block)
        with open("frontend/src/App.jsx", "w") as f:
            f.write(content)
        print("Engine block moved successfully.")
    else:
        print("Transcode button block not found.")
else:
    print("Engine block not found.")
