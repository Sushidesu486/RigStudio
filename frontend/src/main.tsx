import React from 'react'
import ReactDOM from 'react-dom/client'
import App from './App'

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

ReactDOM.createRoot(document.getElementById('root')!).render(<React.StrictMode><App /></React.StrictMode>)
