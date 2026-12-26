import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import '../components/shared/tokens.css'
import './global.css'
import { initAppearanceRuntime } from '../components/shared/appearanceRuntime'
import App from './App'

initAppearanceRuntime()

createRoot(document.getElementById('root') as HTMLElement).render(
  <StrictMode>
    <App />
  </StrictMode>
)
