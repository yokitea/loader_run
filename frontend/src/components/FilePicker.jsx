import React, { useState, useEffect } from 'react';
import { apiFetch } from '../services/tauriBridge';

let invoke = null;
async function getInvoke() {
  if (invoke) return invoke;
  try {
    const mod = await import('@tauri-apps/api/core');
    invoke = mod.invoke;
    return invoke;
  } catch { return null; }
}
function isTauri() {
  return window.__TAURI_INTERNALS__ !== undefined;
}

export default function FilePicker({ isOpen, onClose, onSelect, pickFile = false, targetType = '', promptTitle = '' }) {
  const [currentPath, setCurrentPath] = useState('');
  const [parentPath, setParentPath] = useState('');
  const [items, setItems] = useState([]);
  const [currentProject, setCurrentProject] = useState(null);
  const [loading, setLoading] = useState(false);

  const loadPath = async (path) => {
    setLoading(true);
    try {
      const tauriInvoke = await getInvoke();
      if (tauriInvoke && isTauri()) {
        const data = await tauriInvoke('list_directory', { path: path || '' });
        setCurrentPath(data.current_path);
        setParentPath(data.parent_path);
        setItems(data.items || []);
        setCurrentProject(data.current_project || null);
      } else {
        const res = await apiFetch(`/api/fs/list?path=${encodeURIComponent(path)}`);
        if (res.ok) {
          const data = await res.json();
          setCurrentPath(data.current_path);
          setParentPath(data.parent_path);
          setItems(data.items || []);
          setCurrentProject(data.current_project || null);
        }
      }
    } catch (err) {
      console.error("Error loading path:", err);
    }
    setLoading(false);
  };

  useEffect(() => {
    if (isOpen) {
      loadPath('');
    }
  }, [isOpen]);

  if (!isOpen) return null;

  return (
    <div className="modal-overlay" style={{ zIndex: 10005 }}>
      <div className="modal-content" style={{ maxWidth: '640px', width: '92%' }}>
        <div className="modal-header" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
          <h3 style={{ margin: 0, fontSize: '1.05rem', color: '#f3f4f6', display: 'flex', alignItems: 'center', gap: '8px' }}>
            <span>{promptTitle || (pickFile ? '📄 Select File / SDK Archive' : '📁 Open Project / Folder')}</span>
            {isTauri() && <span style={{ fontSize: '0.6rem', background: '#22c55e', color: '#fff', padding: '1px 5px', borderRadius: '3px' }}>TAURI</span>}
          </h3>
          <button className="btn btn-secondary" onClick={onClose} style={{ padding: '0.25rem 0.65rem', lineHeight: 1 }}>✕</button>
        </div>

        <div className="modal-body" style={{ minHeight: '340px', maxHeight: '55vh', overflowY: 'auto' }}>
          <div style={{ marginBottom: '0.75rem', display: 'flex', gap: '0.5rem' }}>
            <button className="btn btn-secondary" onClick={() => loadPath(parentPath)} disabled={!parentPath} style={{ padding: '0.4rem 0.8rem', fontSize: '0.85rem' }}>
              ⬆️ Up
            </button>
            <input
              autoComplete="off"
              spellCheck="false"
              type="text"
              value={currentPath || "Root"}
              readOnly
              style={{ flexGrow: 1, padding: '0.4rem 0.75rem', fontSize: '0.82rem', background: '#18181b', color: '#d1d5db', border: '1px solid #3f3f46', borderRadius: '4px' }}
            />
          </div>

          {currentProject && !pickFile && (
            <div style={{
              background: 'linear-gradient(135deg, rgba(232, 106, 37, 0.18) 0%, rgba(20, 20, 24, 0.95) 100%)',
              border: '1px solid #E86A25',
              borderRadius: '6px',
              padding: '0.85rem 1rem',
              marginBottom: '1rem',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-between',
              gap: '12px',
              boxShadow: '0 4px 14px rgba(232, 106, 37, 0.15)'
            }}>
              <div style={{ flex: 1, minWidth: 0 }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: '6px', marginBottom: '2px' }}>
                  <span style={{ fontSize: '0.7rem', fontWeight: 800, letterSpacing: '0.5px', background: '#E86A25', color: '#fff', padding: '2px 6px', borderRadius: '3px' }}>
                    {currentProject.type ? currentProject.type.toUpperCase() : 'PROJECT'}
                  </span>
                  <span style={{ fontSize: '0.72rem', color: '#9ca3af' }}>
                    {currentProject.clips_count !== undefined ? `${currentProject.clips_count} Clips` : ''} {currentProject.shoot_date ? `• ${currentProject.shoot_date}` : ''}
                  </span>
                </div>
                <div style={{ fontSize: '1.05rem', fontWeight: 700, color: '#f3f4f6', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
                  🎬 {currentProject.title}
                </div>
                {currentProject.director && (
                  <div style={{ fontSize: '0.75rem', color: '#9ca3af', marginTop: '2px' }}>
                    Dir: {currentProject.director} {currentProject.dop ? `| DoP: ${currentProject.dop}` : ''}
                  </div>
                )}
              </div>
              <button
                className="btn btn-primary"
                onClick={() => onSelect(currentPath)}
                style={{
                  padding: '0.6rem 1.1rem',
                  fontSize: '0.85rem',
                  fontWeight: 700,
                  letterSpacing: '0.5px',
                  background: '#E86A25',
                  color: '#fff',
                  border: 'none',
                  borderRadius: '4px',
                  cursor: 'pointer',
                  whiteSpace: 'nowrap',
                  boxShadow: '0 2px 8px rgba(232, 106, 37, 0.4)'
                }}
              >
                OPEN THIS PROJECT ➔
              </button>
            </div>
          )}

          {loading ? (
            <div style={{ textAlign: 'center', padding: '3rem 1rem', color: '#9ca3af' }}>
              <div>⏳ Loading folder contents...</div>
            </div>
          ) : (
            <ul className="fs-list" style={{ listStyle: 'none', padding: 0, margin: 0 }}>
              {items.length === 0 && (
                <li style={{ padding: '1.5rem', textAlign: 'center', color: '#6b7280', fontSize: '0.85rem' }}>
                  (Folder is empty)
                </li>
              )}
              {items.map((item, idx) => {
                const isProj = !!item.project_info;
                const pInfo = item.project_info || {};
                const nameLower = (item.name || '').toLowerCase();
                const isArchive = nameLower.endsWith('.zip') || nameLower.endsWith('.tar.gz') || nameLower.endsWith('.tgz') || nameLower.endsWith('.tar') || nameLower.endsWith('.7z') || nameLower.endsWith('.gz');

                return (
                  <li
                    key={idx}
                    className="fs-item"
                    onClick={() => {
                      if (item.is_dir) {
                        loadPath(item.path);
                      } else if (pickFile) {
                        onSelect(item.path);
                      }
                    }}
                    style={{
                      padding: isProj ? '0.75rem 0.9rem' : '0.5rem 0.75rem',
                      marginBottom: isProj ? '0.4rem' : '0.15rem',
                      borderRadius: '4px',
                      background: isArchive ? 'rgba(59, 130, 246, 0.1)' : isProj ? 'rgba(232, 106, 37, 0.08)' : 'rgba(255, 255, 255, 0.02)',
                      border: isArchive ? '1px solid rgba(59, 130, 246, 0.4)' : isProj ? '1px solid rgba(232, 106, 37, 0.35)' : '1px solid transparent',
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'space-between',
                      cursor: 'pointer',
                      transition: 'all 0.15s ease'
                    }}
                  >
                    <div style={{ display: 'flex', alignItems: 'center', gap: '10px', flex: 1, minWidth: 0 }}>
                      <span className="fs-icon" style={{ fontSize: isProj ? '1.25rem' : '1.1rem' }}>
                        {isProj ? '🎬' : item.is_dir ? '📁' : isArchive ? '📦' : '📄'}
                      </span>
                      <div style={{ flex: 1, minWidth: 0 }}>
                        {isProj ? (
                          <>
                            <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
                              <span style={{ fontSize: '0.92rem', fontWeight: 700, color: '#f3f4f6', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
                                {pInfo.title}
                              </span>
                              <span style={{ fontSize: '0.62rem', fontWeight: 800, background: '#E86A25', color: '#fff', padding: '1px 5px', borderRadius: '3px' }}>
                                {pInfo.type ? pInfo.type.toUpperCase() : 'PROJECT'}
                              </span>
                            </div>
                            <div style={{ fontSize: '0.72rem', color: '#9ca3af', marginTop: '1px', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
                              Folder: <span style={{ color: '#d1d5db' }}>{item.name}</span> {pInfo.clips_count !== undefined ? `• ${pInfo.clips_count} Clips` : ''} {pInfo.shoot_date ? `• ${pInfo.shoot_date}` : ''}
                            </div>
                          </>
                        ) : (
                          <div style={{ fontSize: '0.85rem', color: isArchive ? '#60a5fa' : item.is_dir ? '#e5e7eb' : '#9ca3af', fontWeight: isArchive ? 600 : 400, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
                            {item.name}
                          </div>
                        )}
                      </div>
                    </div>

                    {isProj && !pickFile && (
                      <button
                        onClick={(e) => {
                          e.stopPropagation();
                          onSelect(item.path);
                        }}
                        style={{
                          marginLeft: '10px',
                          padding: '0.35rem 0.75rem',
                          fontSize: '0.75rem',
                          fontWeight: 700,
                          background: '#E86A25',
                          color: '#fff',
                          border: 'none',
                          borderRadius: '4px',
                          cursor: 'pointer',
                          whiteSpace: 'nowrap'
                        }}
                      >
                        OPEN ➔
                      </button>
                    )}

                    {pickFile && !item.is_dir && (
                      <button
                        onClick={(e) => {
                          e.stopPropagation();
                          onSelect(item.path);
                        }}
                        style={{
                          marginLeft: '10px',
                          padding: '0.3rem 0.75rem',
                          fontSize: '0.75rem',
                          fontWeight: 700,
                          background: isArchive ? '#2563eb' : '#3f3f46',
                          color: '#fff',
                          border: 'none',
                          borderRadius: '4px',
                          cursor: 'pointer',
                          whiteSpace: 'nowrap'
                        }}
                      >
                        Select
                      </button>
                    )}
                  </li>
                );
              })}
            </ul>
          )}
        </div>

        <div className="modal-header" style={{ borderTop: '1px solid var(--border-color)', borderBottom: 'none', justifyContent: 'space-between', alignItems: 'center', gap: '1rem', paddingTop: '0.75rem' }}>
          <div style={{ fontSize: '0.78rem', color: '#9ca3af', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', maxWidth: '320px' }}>
            {currentProject ? `Project: ${currentProject.title}` : currentPath ? `Path: ${currentPath.split('/').pop()}` : ''}
          </div>
          <div style={{ display: 'flex', gap: '0.5rem' }}>
            <button className="btn btn-secondary" onClick={onClose} style={{ padding: '0.45rem 0.9rem', fontSize: '0.85rem' }}>Cancel</button>
            {!pickFile && (
              <button
                className="btn btn-primary"
                onClick={() => onSelect(currentPath)}
                disabled={!currentPath}
                style={{ padding: '0.45rem 1rem', fontSize: '0.85rem', fontWeight: 600 }}
              >
                {currentProject ? `Open "${currentProject.title}"` : 'Select Folder'}
              </button>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
