import { expect, test } from '@playwright/test'
import { composerFixture } from './composer-fixture'
import { setWebSearch } from './composer-tools'

/** Home and composer reach: live surface changes, keyboard-aware composer, chip target size, short screens. */

test.use({ serviceWorkers: 'block' })

const chips = (page: import('@playwright/test').Page) =>
  page.getByRole('group', { name: '만들 것' }).getByRole('button')

test('a surface switched on elsewhere shows on the open home screen when the tab is back in view', { tag: '@phone' }, async ({ page }, info) => {
  const kinds = ['chat', 'report', 'slides']
  const { unexpected } = await composerFixture(page, info, { kinds })
  await page.goto('/')
  await expect(chips(page)).toHaveText(['챗', '보고서', '슬라이드'])

  // An admin turns image on in another window; this tab comes back into view.
  kinds.push('image')
  await page.evaluate(() => {
    document.dispatchEvent(new Event('visibilitychange'))
    window.dispatchEvent(new Event('focus'))
  })
  await expect(chips(page)).toHaveText(['챗', '보고서', '슬라이드', '이미지'])
  expect(unexpected).toEqual([])
})

test('the composer draws a focus ring when the keyboard reaches the prompt', async ({ page }, info) => {
  const { unexpected } = await composerFixture(page, info)
  await page.goto('/')
  const input = page.getByLabel('프롬프트 입력')
  await expect(input).toBeVisible()
  const box = input.locator('xpath=ancestor::div[contains(@class, "rounded-panel")][1]')
  const ring = () => box.evaluate((el) => getComputedStyle(el).boxShadow)
  // Home focuses the prompt on arrival; measure from a blurred box.
  await input.blur()
  await expect.poll(() => input.evaluate((el) => el === document.activeElement)).toBe(false)
  const before = await ring()
  await input.focus()
  await expect(input).toBeFocused()
  await expect.poll(ring).not.toBe(before)
  expect(unexpected).toEqual([])
})

test('a chip × is at least 24px square', { tag: '@phone' }, async ({ page }, info) => {
  const { unexpected } = await composerFixture(page, info)
  await page.goto('/')
  await setWebSearch(page, '항상')
  const remove = page.getByRole('button', { name: '웹 검색 자동으로 되돌리기' })
  await expect(remove).toBeVisible()
  const size = await remove.boundingBox()
  expect(size!.width).toBeGreaterThanOrEqual(24)
  expect(size!.height).toBeGreaterThanOrEqual(24)
  expect(unexpected).toEqual([])
})

test('on a phone every surface chip shows, wrapped and centred', { tag: '@phone' }, async ({ page }, info) => {
  await page.setViewportSize({ width: 390, height: 844 })
  const { unexpected } = await composerFixture(page, info)
  await page.goto('/')
  const all = chips(page)
  await expect(all.first()).toBeVisible()
  const boxes = await all.evaluateAll((els) => els.map((el) => el.getBoundingClientRect().toJSON() as DOMRect))
  expect(boxes.length).toBeGreaterThan(3)
  for (const box of boxes) {
    expect(box.left).toBeGreaterThanOrEqual(0)
    expect(box.right).toBeLessThanOrEqual(390)
  }
  // More than one row, each centred.
  const rows = [...new Set(boxes.map((box) => Math.round(box.top)))]
  expect(rows.length).toBeGreaterThan(1)
  for (const top of rows) {
    const row = boxes.filter((box) => Math.round(box.top) === top)
    const left = Math.min(...row.map((box) => box.left))
    const right = 390 - Math.max(...row.map((box) => box.right))
    expect(Math.abs(left - right)).toBeLessThanOrEqual(2)
  }
  expect(unexpected).toEqual([])
})

for (const [name, viewport] of [
  ['200% zoom', { width: 640, height: 450 }],
  ['a phone on its side', { width: 844, height: 390 }],
] as const) {
  test(`at ${name} the greeting stays above the composer dock`, { tag: '@phone' }, async ({ page }, info) => {
    await page.setViewportSize(viewport)
    const { unexpected } = await composerFixture(page, info)
    await page.goto('/')
    const dock = page.getByTestId('home-dock')
    await expect(dock).toBeVisible()
    // The greeting stays the page's heading for screen readers.
    await expect(page.getByRole('heading', { level: 1 })).toHaveCount(1)
    const dockTop = (await dock.boundingBox())!.y
    const heading = (await page.getByRole('heading', { level: 1 }).boundingBox())!
    expect(heading.y + heading.height).toBeLessThanOrEqual(dockTop)
    expect(unexpected).toEqual([])
  })
}
