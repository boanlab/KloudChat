import { expect, test, type Page } from '@playwright/test'
import { mockApp } from './chat-fixture'

/** An admin screen for something that is not there. */

const shots = process.env.SCREEN_SHOTS
/** The whole page at once: the app scrolls inside its own panes, so the window grows to fit them. */
async function wholePage(page: Page, path: string) {
  const size = page.viewportSize()!
  const height = await page.evaluate(() => Math.max(
    document.documentElement.scrollHeight,
    ...[...document.querySelectorAll('*')].filter((el) => {
      const style = getComputedStyle(el)
      return /(auto|scroll)/.test(style.overflowY) && el.scrollHeight > el.clientHeight + 4
    }).map((el) => el.scrollHeight + el.getBoundingClientRect().top),
  ))
  await page.setViewportSize({ width: size.width, height: Math.min(Math.ceil(height) + 40, 5000) })
  await page.waitForTimeout(300)
  await page.screenshot({ path })
  await page.setViewportSize(size)
}
async function shot(page: Page, name: string, target?: import('@playwright/test').Locator | 'full') {
  if (!shots) return
  const path = `${shots}/admin/${name}-${page.viewportSize()?.width ?? 1440}.png`
  if (target === 'full') return void (await wholePage(page, path))
  if (target) return void (await target.screenshot({ path }))
  await page.screenshot({ path })
}

test('a publication that does not exist says so, with the way back to the list', { tag: '@phone' }, async ({ page }) => {
  await mockApp(page)
  await page.route('**/api/admin/publications/**', (route) =>
    route.fulfill({ status: 404, json: { detail: 'publication_not_found' } }))
  await page.goto('/admin/publications/00000000000000000000000000000000')
  await expect(page.getByText('챗봇을 찾을 수 없습니다')).toBeVisible({ timeout: 15_000 })
  await expect(page.getByText(/목록을 새로 고치지 못했습니다/)).toHaveCount(0)
  await expect(page.getByRole('link', { name: '목록으로' })).toHaveAttribute('href', '/admin/publications')
  await shot(page, 'publication-missing')
})
