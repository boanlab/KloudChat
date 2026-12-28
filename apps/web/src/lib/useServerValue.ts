import { useEffect, useRef, type Dispatch, type SetStateAction } from 'react'

const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b)

/** The field after the server's value moved from `before` to `now`: an edit in it is kept. */
export function followServer<T>(field: T, before: T, now: T): T {
  // what was just saved may come back tidied (「 name 」 → 「name」), a blank as the default
  const tidied = typeof field === 'string' && typeof now === 'string' &&
    (field.trim() === now || (!field.trim() && now !== before))
  return same(field, before) || tidied ? now : field
}

/** Keeps a form field on the server's value (undefined: not loaded) without dropping what was typed:
 *  saving one field of a page reloads the settings of all of them. */
export function useServerValue<T>(value: T | undefined, set: Dispatch<SetStateAction<T>>) {
  const shown = useRef<T | undefined>(undefined)
  const key = JSON.stringify(value)
  useEffect(() => {
    if (value === undefined) return
    const before = shown.current
    shown.current = value
    set((field) => (before === undefined ? value : followServer(field, before, value)))
    // compared by content: every reload makes new objects
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key])
}
