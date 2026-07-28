import React, { useState, useEffect } from 'react';

export default function FilePicker({ isOpen, onClose, onSelect, pickFile = false }) {
  const [currentPath, setCurrentPath] = useState('');
  const [parentPath, setParentPath] = useState('');
  const [items, setItems] = useState([]);
  const [loading, setLoading] = useState(false);

  const loadPath = async (path) => {
    setLoading(true);
    try {
      const res = await fetch(`http://127.0.0.1:8000/api/fs/list?path=${encodeURIComponent(path)}`);
      if (res.ok) {
        const data = await res.json();
        setCurrentPath(data.current_path);
        setParentPath(data.parent_path);
        setItems(data.items);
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
    <div className="modal-overlay" style={{ zIndex: 1100 }}>
      <div className="modal-content">
        <div className="modal-header">
          <h3>{pickFile ? 'Select File' : 'Select Folder'}</h3>
          <button className="btn btn-secondary" onClick={onClose} style={{padding: '0.25rem 0.75rem'}}>X</button>
        </div>
        <div className="modal-body" style={{ minHeight: '300px' }}>
          <div style={{ marginBottom: '1rem', display: 'flex', gap: '0.5rem' }}>
            <button className="btn btn-secondary" onClick={() => loadPath(parentPath)} disabled={!parentPath}>
              ⬆️ Up
            </button>
            <input 
              type="text" 
              value={currentPath} 
              readOnly 
              style={{ flexGrow: 1 }} 
            />
          </div>
          
          {loading ? (
            <p>Loading...</p>
          ) : (
            <ul className="fs-list">
              {items.map((item, idx) => (
                <li key={idx} className="fs-item" onClick={() => {
                  if (item.is_dir) {
                    loadPath(item.path);
                  } else if (pickFile && item.name.toLowerCase().endsWith('.cube')) {
                    onSelect(item.path);
                  }
                }}>
                  <span className="fs-icon">{item.is_dir ? '📁' : '📄'}</span>
                  <span style={{ opacity: (!item.is_dir && pickFile && !item.name.toLowerCase().endsWith('.cube')) ? 0.3 : 1 }}>{item.name}</span>
                </li>
              ))}
            </ul>
          )}
        </div>
        <div className="modal-header" style={{ borderTop: '1px solid var(--border-color)', borderBottom: 'none', justifyContent: 'flex-end', gap: '1rem' }}>
          <button className="btn btn-secondary" onClick={onClose}>Cancel</button>
          {!pickFile && (
            <button className="btn btn-primary" onClick={() => onSelect(currentPath)} disabled={!currentPath}>Select Current Folder</button>
          )}
        </div>
      </div>
    </div>
  );
}
