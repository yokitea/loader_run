import re

with open('frontend/src/App.jsx', 'r') as f:
    content = f.read()

# 1. Update disabled logic for TRANSCODE and PREPARATION
content = content.replace(
    '''<button className={`tab-button ${activeTab === 3 ? 'active' : ''}`} disabled={!(projectTitle && (projectType !== 'series' || episode))} onClick={() => setActiveTab(3)}>🎞️ TRANSCODE</button>''',
    '''<button className={`tab-button ${activeTab === 3 ? 'active' : ''}`} disabled={!(projectTitle && (projectType !== 'series' || episode)) || clips.length === 0} onClick={() => setActiveTab(3)}>🎞️ TRANSCODE</button>'''
)

content = content.replace(
    '''<button className={`tab-button ${activeTab === 4 ? 'active' : ''}`} disabled={!(projectTitle && (projectType !== 'series' || episode))} onClick={() => setActiveTab(4)}>🔍 PREPARATION</button>''',
    '''<button className={`tab-button ${activeTab === 4 ? 'active' : ''}`} disabled={!(projectTitle && (projectType !== 'series' || episode)) || clips.length === 0} onClick={() => setActiveTab(4)}>🔍 PREPARATION</button>'''
)

# 2. Add progress bar to TRANSCODE tab (activeTab === 3)
transcode_button_block = '''              <div style={{ display: 'flex', gap: '1rem', flexWrap: 'wrap' }}>
                <button className="btn btn-secondary" onClick={handleTranscode} disabled={progressState?.status === 'running' || clips.length === 0}>🔄 Transcode & Stills</button>
              </div>'''

progress_bar_code = '''              <div style={{ display: 'flex', gap: '1rem', flexWrap: 'wrap' }}>
                <button className="btn btn-secondary" onClick={handleTranscode} disabled={progressState?.status === 'running' || clips.length === 0}>🔄 Transcode & Stills</button>
              </div>

            {progressState && (progressState.overall_status === 'running' || progressState.overall_status === 'error' || progressState.status === 'running' || progressState.status === 'error') && progressState.progress !== undefined && (
              <div className="progress-container" style={{ marginTop: '1.5rem' }}>
                <div className="progress-text">
                  <span>{progressState.description}</span>
                  <span>{Math.round(progressState.progress)}%</span>
                </div>
                <div className="progress-bar-bg">
                  <div 
                    className="progress-bar-fill" 
                    style={{ width: `${progressState.progress || 0}%`, background: progressState.status === 'error' || progressState.overall_status === 'error' ? 'var(--danger)' : 'var(--accent)' }}
                  ></div>
                </div>
              </div>
            )}'''

content = content.replace(transcode_button_block, progress_bar_code)

with open('frontend/src/App.jsx', 'w') as f:
    f.write(content)

print("Patched.")
