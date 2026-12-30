import { expect, test } from '@playwright/test'
import { composerFixture } from './composer-fixture'
import { setWebSearch, toolNames } from './composer-tools'

/** Home and composer reach: live surface changes, keyboard-aware composer, chip target size, short screens. */

test.use({ serviceWorkers: 'block' })

const chips = (page: import('@playwright/test').Page) =>
  page.getByRole('group', { name: '만들 항목' }).getByRole('button')

test('a maker switched on elsewhere shows in the open home screen when the tab is back in view', { tag: '@phone' }, async ({ page }, info) => {
  const kinds = ['chat']
  const { unexpected } = await composerFixture(page, info, { kinds })
  await page.goto('/')
  await expect(page.getByLabel('프롬프트 입력')).toBeVisible()
  expect(await toolNames(page)).not.toContain('이미지 만들기')

  // An admin turns image on in another window; this tab comes back into view.
  kinds.push('image')
  await page.evaluate(() => {
    document.dispatchEvent(new Event('visibilitychange'))
    window.dispatchEvent(new Event('focus'))
  })
  await expect.poll(() => toolNames(page)).toContain('이미지 만들기')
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
  const remove = page.getByRole('button', { name: '웹 검색을 자동으로 변경' })
  await expect(remove).toBeVisible()
  const size = await remove.boundingBox()
  expect(size!.width).toBeGreaterThanOrEqual(24)
  expect(size!.height).toBeGreaterThanOrEqual(24)
  expect(unexpected).toEqual([])
})

test('a phone offers no chip for the files it cannot edit, and a link still opens them', { tag: '@phone' }, async ({ page }, info) => {
  await page.setViewportSize({ width: 390, height: 844 })
  const { unexpected } = await composerFixture(page, info)
  await page.goto('/')
  await expect(page.getByLabel('프롬프트 입력')).toBeVisible()
  // Chat alone is no choice: no chip row.
  await expect(chips(page)).toHaveCount(0)
  await page.goto('/new/report')
  await expect(chips(page)).toHaveText(['챗', '보고서'])
  await expect(page.getByRole('button', { name: '보고서', exact: true })).toHaveAttribute('aria-pressed', 'true')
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

test('on a phone settings open as a list, and a file row keeps its actions behind ⋯ and 「선택」', { tag: '@phone' }, async ({ page }, info) => {
  await page.setViewportSize({ width: 390, height: 844 })
  const { unexpected, deletes } = await composerFixture(page, info, { files: [{
    id: 'f1', name: '분기 실적.pdf', size: 1200, mime: 'application/pdf', tokens: 10, projectId: null, sessionId: null,
    origin: 'upload', preview: '', error: null, createdAt: '2026-10-16T00:00:00.000Z',
  }] })
  await page.goto('/settings')
  await page.getByRole('link', { name: '프로필' }).click()
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('프로필')
  await page.getByRole('link', { name: '설정으로 돌아가기' }).click()
  await expect(page.getByRole('button', { name: '로그아웃' })).toBeVisible()

  await page.goto('/files')
  await expect(page.getByTestId('file-row')).toHaveCount(1)
  await expect(page.getByRole('checkbox')).toHaveCount(0)
  await page.getByRole('button', { name: '선택', exact: true }).click()
  await page.getByRole('checkbox', { name: '분기 실적.pdf 선택' }).check()
  await expect(page.getByRole('button', { name: '선택 삭제' })).toBeVisible()
  await page.getByRole('button', { name: '완료' }).click()
  await expect(page.getByRole('checkbox')).toHaveCount(0)

  await page.getByRole('button', { name: '분기 실적.pdf 더보기' }).click()
  await page.getByRole('button', { name: '분기 실적.pdf 삭제' }).click()
  await page.getByRole('dialog').getByRole('button', { name: '삭제', exact: true }).click()
  await expect.poll(() => deletes.length).toBe(1)
  expect(unexpected).toEqual([])
})
