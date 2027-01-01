import React from 'react'
import ReactDOM from 'react-dom/client'
import App from './App'

class AppErrorBoundary extends React.Component<React.PropsWithChildren, { error?: Error }> {
  state: { error?: Error } = {}

  static getDerivedStateFromError(error: Error) {
    return { error }
  }

  render() {
    if (this.state.error) {
      const error = this.state.error
      return <pre style={{ margin: 24, padding: 16, background: '#160d12', color: '#ffb4c0', whiteSpace: 'pre-wrap', font: '13px/1.45 monospace' }}>
        {`RigStudio render error\n${error.stack || error.message}`}
      </pre>
    }
    return this.props.children
  }
}

function showBootError(message: string) {
  const root = document.getElementById('root')
  if (!root) return
  root.innerHTML = `<pre style="margin:24px;padding:16px;background:#160d12;color:#ffb4c0;white-space:pre-wrap;font:13px/1.45 monospace">${message.replace(/[&<>]/g, char => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;' }[char] ?? char))}</pre>`
}

window.addEventListener('error', event => {
  showBootError(`RigStudio boot error\n${event.error?.stack || event.message}`)
})
window.addEventListener('unhandledrejection', event => {
  showBootError(`RigStudio promise rejection\n${event.reason?.stack || event.reason}`)
})

ReactDOM.createRoot(document.getElementById('root')!).render(<React.StrictMode><AppErrorBoundary><App /></AppErrorBoundary></React.StrictMode>)
