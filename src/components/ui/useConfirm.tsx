import { useState, useCallback } from 'react'
import ConfirmDialog, { type ConfirmOptions } from './ConfirmDialog'

/**
 * Hook form, so a call site reads about as directly as `window.confirm` did:
 *
 *     const confirm = useConfirm()
 *     ...
 *     confirm({ title: …, danger: true }, async () => { await remove() })
 */
export function useConfirm() {
  const [state, setState] = useState<{
    options: ConfirmOptions
    action: () => void | Promise<void>
  } | null>(null)

  const ask = useCallback(
    (options: ConfirmOptions, action: () => void | Promise<void>) =>
      setState({ options, action }),
    [],
  )

  const dialog = (
    <ConfirmDialog
      open={state !== null}
      options={state?.options ?? null}
      onCancel={() => setState(null)}
      onConfirm={async () => {
        await state?.action()
        setState(null)
      }}
    />
  )

  return { ask, dialog }
}
