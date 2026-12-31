import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import '../components/shared/tokens.css'
import './global.css'
import { markHiddenWindow } from '../bots/windowHidden'
import { initAppearanceRuntime } from '../components/shared/appearanceRuntime'
import { ignoreHeldEnter } from '../components/shared/heldEnter'
import App from './App'

initAppearanceRuntime()
markHiddenWindow()
ignoreHeldEnter()

createRoot(document.getElementById('root') as HTMLElement).render(
  <StrictMode>
    <App />
  </StrictMode>
)
