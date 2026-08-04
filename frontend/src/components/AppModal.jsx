import { useState, useCallback } from 'react'

/**
 * useAppModal – replaces window.alert() and window.confirm()
 * so dialogs never show "127.0.0.1:8000 says"
 *
 * Returns: { modal, showAlert, showConfirm }
 *   - showAlert(msg)              → Promise<void>
 *   - showConfirm(msg)            → Promise<boolean>
 *   - modal                       → JSX to render in the tree
 */
export function useAppModal() {
  const [state, setState] = useState(null)
  // state shape: { type: 'alert'|'confirm', message, resolve }

  const showAlert = useCallback((message) => {
    return new Promise((resolve) => {
      setState({ type: 'alert', message, resolve })
    })
  }, [])

  const showConfirm = useCallback((message) => {
    return new Promise((resolve) => {
      setState({ type: 'confirm', message, resolve })
    })
  }, [])

  const handleOk = () => {
    const resolve = state?.resolve
    setState(null)
    resolve?.(true)
  }

  const handleCancel = () => {
    const resolve = state?.resolve
    setState(null)
    resolve?.(false)
  }

  const modal = state ? (
    <div style={{
      position: 'fixed', inset: 0, zIndex: 99999,
      background: 'rgba(0,0,0,0.65)',
      display: 'flex', alignItems: 'center', justifyContent: 'center',
    }}>
      <div style={{
        background: '#1e1e20',
        border: '1px solid #3a3a3c',
        borderRadius: '14px',
        padding: '28px 32px 24px',
        minWidth: '360px',
        maxWidth: '520px',
        boxShadow: '0 24px 60px rgba(0,0,0,0.7)',
        fontFamily: 'Inter, system-ui, sans-serif',
      }}>
        {/* Title bar */}
        <div style={{
          display: 'flex', alignItems: 'center', gap: '10px',
          marginBottom: '16px',
        }}>
          <div style={{
            width: '32px', height: '32px', borderRadius: '8px',
            background: 'linear-gradient(135deg, #E86A25, #c05520)',
            display: 'flex', alignItems: 'center', justifyContent: 'center',
            fontSize: '16px', flexShrink: 0,
          }}>
            {state.type === 'confirm' ? '⚠️' : 'ℹ️'}
          </div>
          <span style={{ fontWeight: 700, fontSize: '1rem', color: '#f3f4f6' }}>
            LoaderFlow
          </span>
        </div>

        {/* Message */}
        <div style={{
          color: '#d1d5db',
          fontSize: '0.92rem',
          lineHeight: '1.6',
          whiteSpace: 'pre-wrap',
          marginBottom: '24px',
        }}>
          {state.message}
        </div>

        {/* Buttons */}
        <div style={{
          display: 'flex', gap: '10px', justifyContent: 'flex-end',
        }}>
          {state.type === 'confirm' && (
            <button
              onClick={handleCancel}
              style={{
                padding: '8px 20px', borderRadius: '8px',
                background: 'transparent',
                border: '1px solid #4b5563',
                color: '#9ca3af', cursor: 'pointer',
                fontSize: '0.875rem', fontWeight: 600,
              }}
            >
              Cancel
            </button>
          )}
          <button
            onClick={handleOk}
            style={{
              padding: '8px 24px', borderRadius: '8px',
              background: 'linear-gradient(135deg, #E86A25, #c05520)',
              border: 'none', color: '#fff',
              cursor: 'pointer', fontSize: '0.875rem', fontWeight: 700,
              boxShadow: '0 2px 8px rgba(232,106,37,0.35)',
            }}
          >
            OK
          </button>
        </div>
      </div>
    </div>
  ) : null

  return { modal, showAlert, showConfirm }
}
