import { expect, test } from '@playwright/test'
import { setWebSearch } from './composer-tools'
import { mockApp, model, models } from './chat-fixture'

test('새 대화는 화면의 기본 모델로 시작하고, 선택기에는 모델만 있다 @phone', async ({ page }) => {
  const state = await mockApp(page)
  await page.goto('/new/chat')
  const picker = page.getByRole('button', { name: /Mock · Flash/ })
  await expect(picker).toBeVisible()
  await picker.click()
  await expect(page.getByRole('menuitemradio')).toHaveCount(2)
  await page.keyboard.press('Escape')
  await setWebSearch(page, '끔')
  await page.getByLabel('프롬프트 입력').fill('안녕')
  await page.getByLabel('프롬프트 입력').press('Enter')
  await expect.poll(() => state.creates.length).toBe(1)
  expect(state.creates[0]).toMatchObject({ kind: 'chat', model: 'local/flash', routingMode: 'manual' })
})

test('고른 모델은 그 대화에만 쓰이고, 「기본값으로 저장」하면 다른 기기에서도 그 모델로 시작한다 @phone', async ({ page, browser }) => {
  const state = await mockApp(page)
  await page.goto('/new/chat')
  await page.getByRole('button', { name: /Mock · Flash/ }).click()
  await page.getByRole('menuitemradio', { name: /Mock · Deep/ }).click()
  const picked = page.getByRole('button', { name: /Mock · Deep/ }).first()
  await expect(picked).toBeVisible()
  expect(state.profilePatches).toEqual([])
  await picked.click()
  await page.getByRole('menuitem', { name: /기본값으로 저장/ }).click()
  await expect.poll(() => state.profilePatches.at(-1)).toMatchObject({ preferences: { modelByKind: { chat: 'external/deep' } } })
  const kept = (state.profilePatches.at(-1) as { preferences: { modelByKind: Record<string, string> } }).preferences.modelByKind
  // another device: a fresh browser that has only what the server stored
  const other = await browser.newContext({ baseURL: test.info().project.use.baseURL, viewport: page.viewportSize() ?? undefined })
  const elsewhere = await other.newPage()
  await mockApp(elsewhere, kept)
  await elsewhere.goto('/settings/preferences')
  await expect(elsewhere.getByRole('button', { name: /^챗: / })).toHaveAttribute('aria-label', '챗: Mock · Deep')
  await elsewhere.goto('/new/chat')
  await expect(elsewhere.getByRole('button', { name: /Mock · Deep/ }).first()).toBeVisible()
  await other.close()
})

test('in a narrow column the composer shortens the model name inside its row', async ({ page }) => {
  test.skip((page.viewportSize()?.width ?? 0) < 640, 'desktop layout')
  const long = model('local/long', 'Qwen · Qwen3.8 27b (local) with a long deployment name', 'hybrid')
  await mockApp(page, { chat: 'local/long' }, { catalogue: [long, ...models] })
  // as narrow as the chat column beside an open document
  await page.setViewportSize({ width: 720, height: 900 })
  await page.goto('/new/chat')
  const picker = page.getByRole('button', { name: /Qwen · Qwen3\.8 27b/ })
  await expect(picker).toBeVisible()
  const send = page.getByRole('button', { name: '전송', exact: true })
  const [pick, sent, box] = [await picker.boundingBox(), await send.boundingBox(),
    await page.getByLabel('프롬프트 입력').evaluate((el) => {
      let node: HTMLElement | null = el as HTMLElement
      while (node && !node.className.toString().includes('border')) node = node.parentElement
      const r = (node ?? el).getBoundingClientRect()
      return { x: r.x, width: r.width }
    })]
  expect(pick!.x + pick!.width).toBeLessThanOrEqual(sent!.x + 0.5)
  expect(sent!.x + sent!.width).toBeLessThanOrEqual(box.x + box.width + 0.5)
})
