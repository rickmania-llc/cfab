import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import '../components/shared/tokens.css'
import '../src/global.css'
import { markHiddenWindow } from '../bots/windowHidden'
import { initAppearanceRuntime } from '../components/shared/appearanceRuntime'
import { ignoreHeldEnter } from '../components/shared/heldEnter'
import TerminalWindowApp from './TerminalWindowApp'

initAppearanceRuntime()
markHiddenWindow()
ignoreHeldEnter()

createRoot(document.getElementById('root') as HTMLElement).render(
  <StrictMode>
    <TerminalWindowApp />
  </StrictMode>
)
