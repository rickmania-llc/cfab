// The W2 renderer entry (RD d15-command-center R1, Decision 8
// reconciliation (a)) -- mirrors `src/renderer/src/main.tsx` (W1's own
// entry) exactly: `StrictMode` + `createRoot(...).render(<CommandCenterApp/>)`
// into the `#root` node `index.html` (this directory) provides. A plain
// React tree, never a Dockview root (Decision 4).
import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import '../components/shared/tokens.css'
import '../src/global.css'
import { initAppearanceRuntime } from '../components/shared/appearanceRuntime'
import CommandCenterApp from './CommandCenterApp'

initAppearanceRuntime()

createRoot(document.getElementById('root') as HTMLElement).render(
  <StrictMode>
    <CommandCenterApp />
  </StrictMode>
)
