content = open('frontend/src/App.jsx', encoding='utf-8').read()

bad_part = '''                  <label style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', cursor: 'pointer' }}>
                    <input type="checkbox" checked={renameProxy} onChange={(e) => setRenameProxy(e.target.checked)} />
                      <span className="badge">{clip.fps_str} fps</span>'''

good_part = '''                  <label style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', cursor: 'pointer' }}>
                    <input type="checkbox" checked={renameProxy} onChange={(e) => setRenameProxy(e.target.checked)} />
                    Rename output using metadata (Card_Scene_Shot_Take)
                  </label>
                  <label style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', cursor: 'pointer' }}>
                    Quality:
                    <select value={transcodeQuality} onChange={(e) => setTranscodeQuality(e.target.value)} style={{ padding: '0.25rem', width: 'auto', background: 'rgba(15, 23, 42, 0.5)', border: '1px solid var(--border-color)', color: 'var(--text-main)', borderRadius: '4px' }}>
                      <option value="proxy">Proxy (ProRes Proxy / DNxHR SQ)</option>
                      <option value="final">Final (ProRes 422 HQ / DNxHR HQX)</option>
                    </select>
                  </label>
                </div>
              </div>
              <div style={{ display: 'flex', gap: '0.5rem', flexWrap: 'wrap' }}>
                <button className="btn btn-secondary" onClick={handleTranscode} disabled={progressState?.status === 'running'}>?? Transcode & Stills</button>
                <button className="btn btn-secondary" onClick={handleExport}>?? Export Reports</button>
                <button className="btn btn-success" onClick={handleResolve}>?? Send to DaVinci Resolve</button>
              </div>
            </div>

            {progressState && (
              <div className="progress-container" style={{ marginBottom: '1.5rem' }}>
                <div className="progress-text">
                  <span>{progressState.description}</span>
                  <span>{Math.round(progressState.progress)}%</span>
                </div>
                <div className="progress-bar-bg">
                  <div 
                    className="progress-bar-fill" 
                    style={{ width: \${progressState.progress}%\, background: progressState.status === 'error' ? 'var(--danger)' : '' }}
                  ></div>
                </div>
              </div>
            )}
            
            <div className="clip-grid">
              {clips.map(clip => (
                <div className="clip-card" key={clip.name}>
                  {clip.still_path ? (
                    <img src={\http://127.0.0.1:8000/api/file?path=\\} alt={clip.name} className="clip-img" />
                  ) : (
                    <div className="clip-img" style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', color: '#334155' }}>No Still Available</div>
                  )}
                  
                  <div className="clip-info">
                    <div className="clip-name">
                      {renderStatus(clip.rating)}
                      {clip.name}
                    </div>
                    <div className="clip-meta">
                      <span className="badge">{clip.resolution}</span>
                      <span className="badge">{clip.fps_str} fps</span>'''

if bad_part in content:
    content = content.replace(bad_part, good_part)
    open('frontend/src/App.jsx', 'w', encoding='utf-8').write(content)
    print("Fixed App.jsx")
else:
    print("Could not find the bad part")
