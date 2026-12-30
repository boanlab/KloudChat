/** Smaller differences are browser bars, not a keyboard. */
const KEYBOARD_MIN_PX = 120

/** Fits the app above the on-screen keyboard where the browser only overlays it (iOS Safari).
 *  Browsers that honour `interactive-widget=resizes-content` shrink the page themselves. */
export function followKeyboard(): () => void {
  const viewport = window.visualViewport
  if (!viewport) return () => {}
  const root = document.documentElement
  const update = () => {
    const hidden = window.innerHeight - viewport.height
    // Pinch zoom shrinks the visual viewport too.
    if (hidden < KEYBOARD_MIN_PX || viewport.scale > 1.01) {
      root.style.removeProperty('--app-height')
      root.style.removeProperty('--keyboard-height')
      return
    }
    root.style.setProperty('--app-height', `${viewport.height}px`)
    root.style.setProperty('--keyboard-height', `${hidden}px`)
    // iOS pans the page to the caret; the resized app already shows the whole composer.
    if (document.activeElement?.hasAttribute('data-composer')) window.scrollTo(0, 0)
  }
  update()
  viewport.addEventListener('resize', update)
  viewport.addEventListener('scroll', update)
  return () => {
    viewport.removeEventListener('resize', update)
    viewport.removeEventListener('scroll', update)
  }
}
