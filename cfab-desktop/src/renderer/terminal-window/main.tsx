// The pop-out terminal window's renderer entry -- mirrors the Command
// Center's `main.tsx`: `StrictMode` + `createRoot` into the `#root` node
// `index.html` (this directory) provides. A plain React tree hosting one
// `TerminalView`, never a Dockview root.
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
