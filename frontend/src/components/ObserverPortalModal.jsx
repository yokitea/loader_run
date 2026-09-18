import React, { useState, useEffect, useCallback } from 'react';

import { apiFetch } from '../services/tauriBridge';

export default function ObserverPortalModal({ isOpen, onClose }) {
  const [statusData, setStatusData] = useState(null);
  const [loading, setLoading] = useState(false);
  const [copyFeedback, setCopyFeedback] = useState(false);
  const [pinEnabled, setPinEnabled] = useState(false);
  const [pinCode, setPinCode] = useState('');
  const [useCloudflare, setUseCloudflare] = useState(false);

  const fetchStatus = useCallback(async () => {
    try {
      const res = await apiFetch('/api/observer/status');
      if (res.ok) {
        const data = await res.json();
        setStatusData(data);
        setPinEnabled(data.pin_enabled || false);
        setPinCode(data.pin_code || '');
      }
    } catch (e) {
      console.warn('[ObserverModal] Failed to fetch status:', e);
    }
  }, []);

  useEffect(() => {
    if (isOpen) {
      fetchStatus();
      const interval = setInterval(fetchStatus, 3000);
      return () => clearInterval(interval);
    }
  }, [isOpen, fetchStatus]);

  if (!isOpen) return null;

  const handleToggleBroadcast = async () => {
    setLoading(true);
    try {
      if (statusData?.is_active) {
        await apiFetch('/api/observer/stop', { method: 'POST' });
      } else {
        await apiFetch('/api/observer/start', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            pin_enabled: pinEnabled,
            pin_code: pinCode,
            use_cloudflare: useCloudflare
          })
        });
      }
      await fetchStatus();
    } catch (e) {
      console.error('[ObserverModal] Toggle error:', e);
    } finally {
      setLoading(false);
    }
  };

  const handleSavePinConfig = async () => {
    try {
      await apiFetch('/api/observer/config', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          pin_enabled: pinEnabled,
          pin_code: pinCode
        })
      });
      await fetchStatus();
    } catch (e) {
      console.error('[ObserverModal] Config error:', e);
    }
  };

  const handleCopyUrl = () => {
    const url = statusData?.best_url || statusData?.primary_local_url;
    if (url) {
      navigator.clipboard.writeText(url).then(() => {
        setCopyFeedback(true);
        setTimeout(() => setCopyFeedback(false), 2000);
      });
    }
  };

  const activeUrl = statusData?.best_url || statusData?.primary_local_url || 'http://127.0.0.1:8000/observer';

  return (
    <div
      style={{
        position: 'fixed',
        top: 0,
        left: 0,
        right: 0,
        bottom: 0,
        background: 'rgba(0, 0, 0, 0.75)',
        backdropFilter: 'blur(10px)',
        WebkitBackdropFilter: 'blur(10px)',
        zIndex: 9999,
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        padding: '20px'
      }}
      onClick={onClose}
    >
      <div
        style={{
          background: '#12141c',
          border: '1px solid rgba(255, 255, 255, 0.12)',
          borderRadius: '16px',
          width: '100%',
          maxWidth: '560px',
          boxShadow: '0 24px 60px rgba(0, 0, 0, 0.8), 0 0 1px 1px rgba(255, 255, 255, 0.05)',
          overflow: 'hidden',
          display: 'flex',
          flexDirection: 'column'
        }}
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header */}
        <div
          style={{
            padding: '18px 24px',
            borderBottom: '1px solid rgba(255, 255, 255, 0.08)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            background: 'rgba(255, 255, 255, 0.02)'
          }}
        >
          <div style={{ display: 'flex', alignItems: 'center', gap: '12px' }}>
            <div
              style={{
                width: '36px',
                height: '36px',
                borderRadius: '10px',
                background: statusData?.is_active ? 'rgba(16, 185, 129, 0.15)' : 'rgba(239, 68, 68, 0.15)',
                border: statusData?.is_active ? '1px solid rgba(16, 185, 129, 0.3)' : '1px solid rgba(239, 68, 68, 0.3)',
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'center',
                fontSize: '18px'
              }}
            >
              📡
            </div>
            <div>
              <div style={{ fontWeight: 800, fontSize: '16px', color: '#fff', letterSpacing: '-0.2px' }}>
                Observer Live Village Portal
              </div>
              <div style={{ fontSize: '12px', color: '#9ca3af', marginTop: '2px' }}>
                Remote Wi-Fi & 4G Take Review for Director, DoP & Script
              </div>
            </div>
          </div>
          <button
            onClick={onClose}
            style={{
              background: 'transparent',
              border: 'none',
              color: '#9ca3af',
              fontSize: '20px',
              cursor: 'pointer',
              padding: '4px 8px',
              borderRadius: '6px',
              lineHeight: 1
            }}
          >
            ✕
          </button>
        </div>

        {/* Body Content */}
        <div style={{ padding: '24px', display: 'flex', flexDirection: 'column', gap: '20px' }}>
          {/* Broadcaster Toggle Banner */}
          <div
            style={{
              background: statusData?.is_active ? 'rgba(16, 185, 129, 0.08)' : 'rgba(255, 255, 255, 0.03)',
              border: statusData?.is_active ? '1px solid rgba(16, 185, 129, 0.25)' : '1px solid rgba(255, 255, 255, 0.08)',
              borderRadius: '12px',
              padding: '16px 20px',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-between'
            }}
          >
            <div style={{ display: 'flex', alignItems: 'center', gap: '12px' }}>
              <div
                style={{
                  width: '10px',
                  height: '10px',
                  borderRadius: '50%',
                  background: statusData?.is_active ? '#10b981' : '#6b7280',
                  boxShadow: statusData?.is_active ? '0 0 10px #10b981' : 'none'
                }}
              />
              <div>
                <div style={{ fontWeight: 800, fontSize: '14px', color: '#fff' }}>
                  {statusData?.is_active ? 'Portal Broadcaster is LIVE' : 'Portal Broadcaster is OFFLINE'}
                </div>
                <div style={{ fontSize: '11px', color: '#9ca3af', marginTop: '2px' }}>
                  {statusData?.is_active
                    ? `${statusData.connected_observers_count || 0} crew devices connected`
                    : 'Click start to allow iPads & phones on Wi-Fi to connect'}
                </div>
              </div>
            </div>

            <button
              onClick={handleToggleBroadcast}
              disabled={loading}
              style={{
                background: statusData?.is_active ? '#ef4444' : '#10b981',
                color: '#fff',
                border: 'none',
                padding: '8px 18px',
                borderRadius: '8px',
                fontWeight: 800,
                fontSize: '12px',
                cursor: 'pointer',
                boxShadow: statusData?.is_active ? '0 4px 12px rgba(239, 68, 68, 0.3)' : '0 4px 12px rgba(16, 185, 129, 0.3)'
              }}
            >
              {statusData?.is_active ? '⏹ Stop Broadcast' : '▶ Start Broadcast'}
            </button>
          </div>

          {/* QR Code & Direct URL section */}
          {statusData?.is_active && (
            <div
              style={{
                display: 'grid',
                gridTemplateColumns: '150px 1fr',
                gap: '20px',
                background: '#181b26',
                border: '1px solid rgba(255, 255, 255, 0.08)',
                borderRadius: '12px',
                padding: '16px'
              }}
            >
              {/* QR Code */}
              <div
                style={{
                  background: '#ffffff',
                  borderRadius: '10px',
                  padding: '8px',
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'center',
                  aspectRatio: '1/1',
                  overflow: 'hidden'
                }}
                dangerouslySetInnerHTML={{ __html: statusData?.qr_svg || '' }}
              />

              {/* Instructions & Link */}
              <div style={{ display: 'flex', flexDirection: 'column', justifyContent: 'center', gap: '10px' }}>
                <div style={{ fontSize: '12px', fontWeight: 800, color: '#38bdf8', textTransform: 'uppercase', letterSpacing: '0.5px' }}>
                  📱 Scan with iPad / iPhone Camera
                </div>
                <div style={{ fontSize: '11px', color: '#9ca3af', lineHeight: 1.4 }}>
                  Ensure device is connected to the same Wi-Fi router/hotspot as this DIT laptop.
                </div>

                <div
                  style={{
                    background: '#0e1017',
                    border: '1px solid rgba(255, 255, 255, 0.1)',
                    borderRadius: '8px',
                    padding: '8px 12px',
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'space-between',
                    gap: '8px'
                  }}
                >
                  <span
                    style={{
                      fontFamily: '"JetBrains Mono", monospace',
                      fontSize: '11px',
                      color: '#f3f4f6',
                      overflow: 'hidden',
                      textOverflow: 'ellipsis',
                      whiteSpace: 'nowrap'
                    }}
                  >
                    {activeUrl}
                  </span>
                  <button
                    onClick={handleCopyUrl}
                    style={{
                      background: copyFeedback ? '#10b981' : 'rgba(255, 255, 255, 0.1)',
                      border: 'none',
                      color: '#fff',
                      fontSize: '11px',
                      fontWeight: 700,
                      padding: '4px 10px',
                      borderRadius: '4px',
                      cursor: 'pointer',
                      whiteSpace: 'nowrap'
                    }}
                  >
                    {copyFeedback ? '✓ Copied' : 'Copy'}
                  </button>
                </div>

                <button
                  onClick={() => window.open(activeUrl, '_blank')}
                  style={{
                    background: 'transparent',
                    border: '1px solid rgba(255, 255, 255, 0.15)',
                    color: '#cbd5e1',
                    fontSize: '11px',
                    fontWeight: 700,
                    padding: '6px 12px',
                    borderRadius: '6px',
                    cursor: 'pointer',
                    alignSelf: 'flex-start'
                  }}
                >
                  ↗ Open Preview in Browser
                </button>
              </div>
            </div>
          )}

          {/* Security & Settings */}
          <div
            style={{
              background: '#181b26',
              border: '1px solid rgba(255, 255, 255, 0.08)',
              borderRadius: '12px',
              padding: '16px',
              display: 'flex',
              flexDirection: 'column',
              gap: '12px'
            }}
          >
            <div style={{ fontSize: '12px', fontWeight: 800, color: '#e2e8f0' }}>
              🔒 Security & Access PIN
            </div>
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
              <label style={{ display: 'flex', alignItems: 'center', gap: '8px', cursor: 'pointer', fontSize: '12px', color: '#cbd5e1' }}>
                <input
                  type="checkbox"
                  checked={pinEnabled}
                  onChange={(e) => setPinEnabled(e.target.checked)}
                />
                Require 4-Digit PIN Code for Mobile Viewers
              </label>

              {pinEnabled && (
                <input
                  type="text"
                  maxLength={6}
                  placeholder="e.g. 1234"
                  value={pinCode}
                  onChange={(e) => setPinCode(e.target.value)}
                  style={{
                    background: '#0e1017',
                    border: '1px solid rgba(255, 255, 255, 0.2)',
                    borderRadius: '6px',
                    padding: '4px 10px',
                    color: '#fff',
                    fontFamily: '"JetBrains Mono", monospace',
                    fontSize: '13px',
                    width: '80px',
                    textAlign: 'center'
                  }}
                />
              )}
            </div>

            {pinEnabled && (
              <button
                onClick={handleSavePinConfig}
                style={{
                  alignSelf: 'flex-end',
                  background: 'rgba(59, 130, 246, 0.2)',
                  border: '1px solid rgba(59, 130, 246, 0.4)',
                  color: '#60a5fa',
                  fontSize: '11px',
                  fontWeight: 700,
                  padding: '4px 12px',
                  borderRadius: '6px',
                  cursor: 'pointer'
                }}
              >
                Apply PIN
              </button>
            )}
          </div>
        </div>

        {/* Footer */}
        <div
          style={{
            padding: '14px 24px',
            background: 'rgba(255, 255, 255, 0.02)',
            borderTop: '1px solid rgba(255, 255, 255, 0.08)',
            display: 'flex',
            justifyContent: 'flex-end'
          }}
        >
          <button
            onClick={onClose}
            style={{
              background: '#27272a',
              border: '1px solid #3f3f46',
              color: '#fff',
              fontSize: '12px',
              fontWeight: 700,
              padding: '8px 20px',
              borderRadius: '8px',
              cursor: 'pointer'
            }}
          >
            Close
          </button>
        </div>
      </div>
    </div>
  );
}
