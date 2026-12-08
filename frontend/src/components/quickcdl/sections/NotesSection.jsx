// Extracted from QuickCDLModal.jsx (frontend split, phase 3).

export default function NotesSection({ markDirty, notes, setNotes, slope }) {
  return (
              <div style={{ background: 'var(--card-bg)', padding: '10px 12px', borderRadius: '8px', border: '1px solid var(--border-color)', marginTop: 'auto' }}>
                <div style={{ fontSize: '0.7rem', fontWeight: 800, color: '#94a3b8', letterSpacing: '0.08em', textTransform: 'uppercase', marginBottom: '6px' }}>
                  COLORIST / DIT NOTES
                </div>
                <textarea
                  value={notes}
                  rows={2}
                  onChange={e => { setNotes(e.target.value); markDirty(); }}
                  placeholder="e.g. Day ext sunny, warmed up skin tone +0.02 slope red"
                  style={{
                    width: '100%',
                    background: '#12151b',
                    color: '#f8fafc',
                    border: '1px solid #334155',
                    borderRadius: '4px',
                    padding: '6px 8px',
                    fontSize: '0.75rem',
                    resize: 'vertical',
                    outline: 'none',
                    fontFamily: 'inherit'
                  }}
                />
              </div>
  );
}
