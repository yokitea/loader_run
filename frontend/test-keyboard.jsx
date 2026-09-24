// Manual test harness for QuickCDLModal keyboard fixes (M1/M3/M4/M7).
// Mounts the modal directly with a synthetic clip so the window keydown/keyup
// handlers can be exercised with synthetic KeyboardEvents — no Tauri/backend/
// DeckLink required. Served by vite dev at /test-keyboard.html.
import React from 'react'
import { createRoot } from 'react-dom/client'
import QuickCDLModal from './src/components/QuickCDLModal'

const clip = {
  id: 'harness-clip',
  name: 'HARNESS CLIP',
  scene: '9',
  shot: '9',
  take: '9',
  camera_brand: 'TEST',
  camera_model: 'HARNESS',
  card: 'A',
  fps: 25.0,
  duration_seconds: 10,
  path: 'D:/fake_media/harness_master.mp4',
  proxy_path: 'D:/fake_media/harness_proxy.mp4',
}

createRoot(document.getElementById('root')).render(
  <QuickCDLModal
    clip={clip}
    destDir="D:/fake_dest"
    onClose={() => console.log('harness onClose')}
    onLookSaved={() => {}}
  />
)
