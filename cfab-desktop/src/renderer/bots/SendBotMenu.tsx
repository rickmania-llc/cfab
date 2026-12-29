import { useState } from 'react'
import { Plus } from 'lucide-react'
import { SendBotDialog } from './SendBotDialog'

export interface SendBotMenuProps {
  /** Shows only the plus, in a button of this look. */
  buttonClass?: string
}

export function SendBotMenu({ buttonClass }: SendBotMenuProps) {
  const [isOpen, setIsOpen] = useState(false)
  const open = (): void => setIsOpen(true)
  return (
    <>
      {buttonClass
        ? <button type="button" className={buttonClass} title="Send a bot" aria-label="Send a bot" onClick={open}><Plus size={18} /></button>
        : <button type="button" className="cfab-crew-button cfab-crew-button--primary" onClick={open}><Plus size={14} /> Send a bot</button>}
      {isOpen && <SendBotDialog onClose={() => setIsOpen(false)} />}
    </>
  )
}
