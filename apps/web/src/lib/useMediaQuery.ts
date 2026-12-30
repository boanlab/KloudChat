import { useEffect, useState } from 'react'

/** Subscribes to a media query. Used to switch layout modes, not to hide content. */
export function useMediaQuery(query: string) {
  const [matches, setMatches] = useState(() => window.matchMedia(query).matches)

  useEffect(() => {
    const mql = window.matchMedia(query)
    const onChange = (e: MediaQueryListEvent) => setMatches(e.matches)
    setMatches(mql.matches)
    mql.addEventListener('change', onChange)
    return () => mql.removeEventListener('change', onChange)
  }, [query])

  return matches
}

/** The `phone` variant of index.css, for markup that differs and not only its style. */
export const usePhone = () => useMediaQuery('(pointer: coarse) and (max-width: 64rem), (max-width: 40rem)')

/** Below 1024px the sidebar and the artifact panel become overlays. */
export const useNarrowLayout = () => useMediaQuery('(max-width: 1023px)')

/** A phone whose sidebar is the overlay drawer. */
export function usePhoneDrawer() {
  const phone = usePhone()
  const narrow = useNarrowLayout()
  return phone && narrow
}
