import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import '../components/shared/tokens.css'
import '../src/global.css'
import { initAppearanceRuntime } from '../components/shared/appearanceRuntime'
import TerminalWindowApp from './TerminalWindowApp'

initAppearanceRuntime()

createRoot(document.getElementById('root') as HTMLElement).render(
  <StrictMode>
    <TerminalWindowApp />
  </StrictMode>
)
