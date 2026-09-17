import re

with open('frontend/src/App.jsx', 'r') as f:
    content = f.read()

# 1. Replace the sidebar
old_sidebar = """      <div className="sidebar">
        <div className="sidebar-header">
          <h1>
            <img src="/favicon.png" alt="Logo" style={{ height: '1.2em' }} />
            LoaderFlow
          </h1>
          <div className="subtitle">Data Protection Suite</div>
        </div>
        
        <div className="active-project-box">
          <div className="active-project-label">CURRENT PROJECT</div>
          <div className="active-project-title" title={destDir}>
            {projectTitle ? projectTitle : "No Project Loaded"}
          </div>
          <button 
            className="btn btn-secondary btn-sm" 
            style={{ width: '100%', marginTop: '0.5rem', fontSize: '0.8rem', padding: '0.4rem' }}
            onClick={() => { setPickerTarget('dest'); setPickerOpen(true); }}
          >
            Browse New Project...
          </button>
        </div>
        
        {recentProjects.length > 0 && (
          <div className="recent-projects-box">
            <div className="active-project-label" style={{ marginBottom: '0.5rem' }}>RECENT PROJECTS</div>
            {recentProjects.map((p, idx) => (
              <div 
                key={idx} 
                className="recent-project-item" 
                onClick={() => {
                  setDestDir(p.dir)
                  setReportsAvailable(false)
                  loadMetadata(p.dir)
                  setActiveTab(1)
                }}
                title={p.dir}
              >
                <div className="recent-project-title">{p.title}</div>
                <div className="recent-project-dir">{p.dir.split('/').pop()}</div>
              </div>
            ))}
          </div>
        )}
        
        <div className="tabs-container">
          <button className={`tab-button ${activeTab === 1 ? 'active' : ''}`} onClick={() => setActiveTab(1)}>📝 Metadata</button>
          <button className={`tab-button ${activeTab === 2 ? 'active' : ''}`} onClick={() => setActiveTab(2)}>⚙️ Workspace</button>
          <button className={`tab-button ${activeTab === 4 ? 'active' : ''}`} onClick={() => setActiveTab(3)}>🎞️ Gallery</button>
          {reportsAvailable && <button className={`tab-button ${activeTab === 5 ? 'active' : ''}`} onClick={() => setActiveTab(4)}>📊 Shoot List</button>}
          {reportsAvailable && <button className={`tab-button ${activeTab === 6 ? 'active' : ''}`} onClick={() => setActiveTab(5)}>🖼️ Gallery Rpt</button>}
          <button className={`tab-button ${activeTab === 7 ? "active" : ""}`} onClick={() => setActiveTab(6)}>🔍 Database</button>
        </div>
        
        <div className="sidebar-footer">
          <div style={{ textAlign: 'center', marginBottom: '10px', color: '#ff9900', fontSize: '11px', fontWeight: 'bold', letterSpacing: '1px' }}>
            TRIAL: {trialStatus?.days_remaining || 0} DAYS LEFT
          </div>
          <button onClick={handleQuit} className="btn btn-danger" style={{ width: '100%', marginBottom: '10px' }}>
            ⏻ Quit App
          </button>
          <div style={{ textAlign: 'center' }}>
            <a href="#" onClick={(e) => { e.preventDefault(); setAboutOpen(true); }} style={{ color: '#888', fontSize: '11px', textDecoration: 'underline' }}>
              About & Disclaimer
            </a>
          </div>
        </div>
      </div>"""

new_sidebar = """      <div className="sidebar">
        <div className="sidebar-header" style={{ padding: '1.5rem', borderBottom: '1px solid var(--border-color)' }}>
          <h1 style={{ color: '#f97316', fontSize: '1.25rem', letterSpacing: '1px', display: 'flex', alignItems: 'center', gap: '0.5rem', margin: 0 }}>
            <img src="/favicon.png" alt="Logo" style={{ height: '1.2em' }} />
            LOADERFLOW
          </h1>
          <div className="subtitle" style={{ color: '#6b7280', fontSize: '0.65rem', letterSpacing: '2px', marginTop: '0.5rem', fontWeight: 600 }}>DATA PROTECTION SUITE</div>
        </div>
        
        <div className="active-project-box" style={{ padding: '1.5rem', borderBottom: '1px solid var(--border-color)' }}>
          <div className="active-project-label" style={{ color: '#f97316', fontSize: '0.7rem', fontWeight: 700, letterSpacing: '1px', marginBottom: '0.5rem' }}>CURRENT PROJECT</div>
          <div className="active-project-title" title={destDir} style={{ fontSize: '1.1rem', fontWeight: 600, color: '#f3f4f6', marginBottom: '1rem' }}>
            {projectTitle ? projectTitle : "No Project Loaded"}
          </div>
          <button 
            className="btn btn-secondary btn-sm" 
            style={{ width: '100%', fontSize: '0.75rem', padding: '0.6rem', background: '#262626', border: 'none', color: '#d1d5db', fontWeight: 600, letterSpacing: '1px' }}
            onClick={() => { setPickerTarget('dest'); setPickerOpen(true); }}
          >
            BROWSE NEW PROJECT...
          </button>
        </div>
        
        {recentProjects.length > 0 && (
          <div className="recent-projects-box" style={{ padding: '1rem 1.5rem', borderBottom: '1px solid var(--border-color)' }}>
            <div className="active-project-label" style={{ color: '#6b7280', fontSize: '0.7rem', fontWeight: 700, letterSpacing: '1px', marginBottom: '0.5rem' }}>RECENT PROJECTS</div>
            {recentProjects.map((p, idx) => (
              <div 
                key={idx} 
                className="recent-project-item" 
                onClick={() => {
                  setDestDir(p.dir)
                  setReportsAvailable(false)
                  loadMetadata(p.dir)
                  setActiveTab(1)
                }}
                title={p.dir}
                style={{ marginBottom: '0.5rem', cursor: 'pointer', padding: '0.5rem', borderRadius: '4px', background: 'rgba(255,255,255,0.02)' }}
              >
                <div className="recent-project-title" style={{ fontSize: '0.85rem', color: '#e5e7eb' }}>{p.title}</div>
                <div className="recent-project-dir" style={{ fontSize: '0.7rem', color: '#6b7280' }}>{p.dir.split('/').pop()}</div>
              </div>
            ))}
          </div>
        )}
        
        <div className="tabs-container" style={{ padding: '1.5rem 0', flex: 1, display: 'flex', flexDirection: 'column' }}>
          <button className={`tab-button ${activeTab === 1 ? 'active' : ''}`} onClick={() => setActiveTab(1)}>📝 PROJECT</button>
          <button className={`tab-button ${activeTab === 2 ? 'active' : ''}`} onClick={() => setActiveTab(2)}>⚙️ INGEST</button>
          <button className={`tab-button ${activeTab === 3 ? 'active' : ''}`} onClick={() => setActiveTab(3)}>🎞️ TRANSCODE</button>
          <button className={`tab-button ${activeTab === 4 ? 'active' : ''}`} onClick={() => setActiveTab(4)}>🔍 PREPARATION</button>
          {reportsAvailable && <button className={`tab-button ${activeTab === 5 ? 'active' : ''}`} onClick={() => setActiveTab(5)}>📊 SHOOT LIST</button>}
          {reportsAvailable && <button className={`tab-button ${activeTab === 6 ? 'active' : ''}`} onClick={() => setActiveTab(6)}>🖼️ GALERY</button>}
          <button className={`tab-button ${activeTab === 7 ? 'active' : ''}`} onClick={() => setActiveTab(7)}>🔍 SEARCH CLIP</button>
          
          <div style={{ flex: 1 }}></div>
          
          <button className="tab-button" onClick={() => setSettingsOpen(true)} style={{ marginTop: 'auto', borderTop: '1px solid var(--border-color)', padding: '1rem 1.5rem', background: 'transparent' }}>
            ⚙️ PREFERENCE
          </button>
        </div>
        
        <div className="sidebar-footer" style={{ padding: '1.5rem', borderTop: '1px solid var(--border-color)', background: '#111' }}>
          <div style={{ textAlign: 'center', marginBottom: '15px', color: '#f97316', fontSize: '11px', fontWeight: '800', letterSpacing: '1px' }}>
            TRIAL: {trialStatus?.days_remaining || 0} DAYS LEFT
          </div>
          <button onClick={handleQuit} className="btn btn-danger" style={{ width: '100%', marginBottom: '15px', background: '#262626', color: '#9ca3af', border: '1px solid #374151', padding: '0.6rem', fontSize: '0.8rem', letterSpacing: '1px' }}>
            ⏻ QUIT APP
          </button>
          <div style={{ textAlign: 'center' }}>
            <a id="btn-about" href="#" onClick={(e) => { e.preventDefault(); setAboutOpen(true); }} style={{ color: '#6b7280', fontSize: '11px', textDecoration: 'underline' }}>
              About & Disclaimer
            </a>
          </div>
        </div>
      </div>"""
content = content.replace(old_sidebar, new_sidebar)

# 2. Shift activeTabs to match new layout properly
content = content.replace("activeTab === 6", "activeTab === 7")
content = content.replace("Tab 6: Database", "Tab 7: Database")

content = content.replace("activeTab === 5", "activeTab === 6")
content = content.replace("Tab 5: Gallery Report", "Tab 6: Gallery")

content = content.replace("activeTab === 4", "activeTab === 5")
content = content.replace("Tab 4: Shoot List", "Tab 5: Shoot List")

content = content.replace("activeTab === 3", "activeTab === 4")
content = content.replace("Clip Gallery (", "Report Preparation (")

# 3. Split activeTab 2 into 2 and 3
old_transcode_start = """                )}
              </div>
            )}
            
            <div style={{ marginTop: '2.5rem', paddingTop: '1.5rem', borderTop: '1px solid var(--border-color)' }}>
              <div className="panel-header" style={{ marginBottom: '1rem' }}>
                <span className="panel-header-icon">🔄</span>
                <h2>Post-Ingest Transcode</h2>"""
new_transcode_start = """                )}
              </div>
            )}
          </div>
        )}
        
        {activeTab === 3 && (
          <div className="panel">
            <div style={{ paddingTop: '0' }}>
              <div className="panel-header" style={{ marginBottom: '1rem' }}>
                <span className="panel-header-icon">🔄</span>
                <h2>Post-Ingest Transcode</h2>"""
content = content.replace(old_transcode_start, new_transcode_start)

# Add missing div if needed
# We know from before that after splitting we don't need a missing div because activeTab === 2 splitting preserves the structure.
# BUT wait! If I don't change `activeTab === 2` end, do I miss a div?
# Let's count divs programmatically and append missing closing div if necessary.
open_count = content.count("<div")
close_count = content.count("</div")
if open_count > close_count:
    # Need to add missing divs before the fragment closing
    content = content.replace("    </>\n  )\n}", "    </div>\n    </>\n  )\n}")


with open('frontend/src/App.jsx', 'w') as f:
    f.write(content)
