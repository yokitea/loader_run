import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css'
import App from './App.jsx'
import ClipPlayerView from './components/ClipPlayerView.jsx'
import LiveBroadcastMonitor from './components/LiveBroadcastMonitor.jsx'

/**
 * Window role router.
 *
 * LoaderFlow opens additional webviews (external monitor player, live broadcast
 * monitor) that must never mount the full console tree. Deciding the role HERE -
 * instead of with early returns inside App() - keeps every component's hook
 * order identical on every render (Rules of Hooks).
 */
function Root() {
  const params = new URLSearchParams(window.location.search)

  if (params.get('live_monitor') === 'true') {
    return <LiveBroadcastMonitor />
  }

  if (params.get('player') === 'true') {
    return <ClipPlayerView videoUrl={params.get('videoUrl')} />
  }

  return <App />
}

createRoot(document.getElementById('root')).render(
  <StrictMode>
    <Root />
  </StrictMode>,
)
