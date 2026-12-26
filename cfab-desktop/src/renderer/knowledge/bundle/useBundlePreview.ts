// The preview and password flow both import dialogs share; each dialog narrows the raw preview itself.
import { useCallback, useEffect, useState } from 'react'
import type { CliResult } from '../../../shared/types/cli'

export type BundlePreviewPhase = 'loading' | 'password' | 'preview'

export interface BundlePreview {
  phase: BundlePreviewPhase
  /** The raw `data` of a successful preview, before any narrowing. */
  data: unknown
  error: string | null
  password: string
  setPassword: (value: string) => void
  passwordError: string | null
  unlock: (attempt: string) => void
}

export function useBundlePreview(file: string): BundlePreview {
  const [phase, setPhase] = useState<BundlePreviewPhase>('loading')
  const [data, setData] = useState<unknown>(null)
  const [error, setError] = useState<string | null>(null)
  // The password lives only in component state; it reaches the CLI solely through the spawn environment.
  const [password, setPassword] = useState('')
  const [passwordError, setPasswordError] = useState<string | null>(null)

  const handlePreview = useCallback((response: CliResult): void => {
    const reason = response.ok ? undefined : response.details?.reason
    if (reason === 'password_required' || reason === 'bad_password') {
      setPasswordError(reason === 'bad_password' ? 'That password is wrong, or the file is damaged.' : null)
      setPhase('password')
      return
    }
    setData(response.ok ? (response.data ?? null) : null)
    setError(response.ok ? null : (response.message ?? 'The bundle could not be previewed'))
    setPhase('preview')
  }, [])

  useEffect(() => {
    let cancelled = false
    void window.cfab.cli.mutate('import preview', { file }).then((response) => {
      if (!cancelled) handlePreview(response)
    })
    return () => {
      cancelled = true
    }
  }, [file, handlePreview])

  const unlock = useCallback(
    (attempt: string): void => {
      setPhase('loading')
      void window.cfab.cli.mutate('import preview', { file, password: attempt }).then(handlePreview)
    },
    [file, handlePreview]
  )

  return { phase, data, error, password, setPassword, passwordError, unlock }
}
