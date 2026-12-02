import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import '@fontsource/ibm-plex-sans/400.css'
import '@fontsource/ibm-plex-sans/500.css'
import '@fontsource/ibm-plex-sans/600.css'
import '@fontsource/ibm-plex-mono/400.css'
import '@fontsource/ibm-plex-mono/500.css'
import '@/styles/index.css'
import { App } from '@/app/App'
import { restoreSession } from '@/app/session'

const root = document.getElementById('root')
if (!root) throw new Error('Root element #root not found')

// A reload keeps the user signed in through the refresh cookie.
void restoreSession()

createRoot(root).render(
  <StrictMode>
    <App />
  </StrictMode>,
)
