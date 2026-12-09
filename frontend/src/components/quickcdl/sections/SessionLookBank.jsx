// Extracted from QuickCDLModal.jsx (frontend split, phase 3).
import { fileUrl } from '../../../services/tauriBridge';

export default function SessionLookBank({ clip, destDir, handleDeleteLook, handleRecallLook, isLiveMode, sessionLooks }) {
  return (
    <>
          {sessionLooks.length > 0 && (
            <div style={{
              background: '#07090c',
              borderTop: '1px solid rgba(255, 255, 255, 0.08)',
              padding: '4px 16px',
              display: 'flex',
              flexDirection: 'column',
              gap: '4px',
              flexShrink: 0
            }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
                  <span style={{ fontSize: '0.7rem', fontWeight: 800, color: 'var(--accent)', letterSpacing: '0.5px' }}>
                    SESSION LOOK BANK ({sessionLooks.length})
                  </span>
                  <span style={{ fontSize: '0.65rem', color: '#64748b' }}>
                    • Click card to recall look to {isLiveMode ? 'live camera' : 'active clip'}
                  </span>
                </div>
              </div>
              <div style={{ display: 'flex', gap: '8px', overflowX: 'auto', padding: '2px 0 6px 0', alignItems: 'center' }}>
                {sessionLooks.map(look => (
                  <div
                    key={look.id}
                    onClick={() => handleRecallLook(look)}
                    style={{
                      minWidth: '120px',
                      height: '64px',
                      background: '#12151b',
                      borderRadius: '4px',
                      border: '1px solid rgba(255, 255, 255, 0.1)',
                      cursor: 'pointer',
                      overflow: 'hidden',
                      display: 'flex',
                      flexDirection: 'column',
                      position: 'relative'
                    }}
                    onMouseEnter={e => { e.currentTarget.style.borderColor = 'var(--accent)'; }}
                    onMouseLeave={e => { e.currentTarget.style.borderColor = 'rgba(255, 255, 255, 0.1)'; }}
                    title={`Recall look: SC ${look.scene || '-'} / SH ${look.shot || '-'} / TK ${look.take || '-'}`}
                  >
                    <div style={{ flex: 1, background: '#000', overflow: 'hidden', display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
                      {look.still_file ? (
                        <img
                          src={fileUrl((destDir || '') + '/session_looks/' + look.still_file)}
                          alt="Still"
                          style={{ width: '100%', height: '100%', objectFit: 'cover' }}
                          onError={e => { e.currentTarget.style.display = 'none'; }}
                        />
                      ) : (
                        <span style={{ fontSize: '0.65rem', color: '#64748b' }}>📷 STILL</span>
                      )}
                    </div>
                    <div style={{ padding: '2px 6px', background: '#0a0d12', display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                      <span style={{ fontSize: '0.62rem', fontWeight: 800, color: 'var(--accent)' }}>
                        SC {look.scene || '1'}/SH {look.shot || '1'}/TK {look.take || '1'}
                      </span>
                      <button
                        onClick={e => { e.stopPropagation(); handleDeleteLook(look.id); }}
                        style={{ background: 'none', border: 'none', color: '#64748b', cursor: 'pointer', padding: 0, fontSize: '0.65rem' }}
                        title="Delete look from bank"
                      >
                        ✕
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}
    </>
  );
}
