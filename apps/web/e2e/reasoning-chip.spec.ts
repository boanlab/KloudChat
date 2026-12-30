import { expect, test, type Page } from '@playwright/test'
import { setWebSearch } from './composer-tools'
import { mockApp, model, now, sessionId } from './chat-fixture'

/** Reasoning effort sits in the model menu; the button names it only when it is changed. */

const steerable = [model('local/flash', 'Mock · Flash', 'hybrid', 0, true)]

const picker = (page: Page) => page.locator('button[data-reasoning]')
const pick = async (page: Page, mode: string) => {
  await picker(page).click()
  await page.getByTestId('reasoning-modes').getByRole('menuitemradio', { name: mode }).click()
}

async function send(page: Page, text: string) {
  await setWebSearch(page, '끔')
  await page.getByLabel('프롬프트 입력').fill(text)
  await page.getByLabel('프롬프트 입력').press('Enter')
}

test('추론: 고르면 대화에 남고, 새로 열어도 그대로이며, 질문과 함께 가고, 답 줄에 쓴 강도를 적는다 @phone', async ({ page }) => {
  const state = await mockApp(page, undefined, {
    opened: true, catalogue: steerable, reasoning: { mode: 'deep', effort: 'high' }, showUsage: true,
  })
  await page.goto(`/s/${sessionId}`)
  await expect(picker(page)).toHaveAttribute('data-reasoning', 'auto')
  await expect(page.getByTestId('model-effort')).toHaveCount(0)
  await pick(page, '깊게')
  await expect.poll(() => state.patches.at(-1)).toMatchObject({ reasoningMode: 'deep' })
  await expect(page.getByTestId('model-effort')).toHaveText('깊게')

  // kept on the conversation: a reload starts from it
  await page.reload()
  await expect(page.getByTestId('model-effort')).toHaveText('깊게')

  await send(page, '모놀리식을 쪼갤지 판단해 줘')
  await expect.poll(() => state.turns.at(-1)).toMatchObject({ reasoning: 'deep' })
  await expect(page.getByTestId('usage-reasoning')).toHaveText(/깊게 · high/)
  const width = page.viewportSize()?.width ?? 1440
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width)
})

test('홈 화면에서 고른 추론은 새 대화가 가져가고 첫 질문과 함께 간다', async ({ page }) => {
  const state = await mockApp(page, undefined, { catalogue: steerable, showUsage: true })
  await page.goto('/new/chat')
  await pick(page, '빠르게')
  await expect(page.getByTestId('model-effort')).toHaveText('빠르게')
  await send(page, '안녕')
  await expect.poll(() => state.creates.length).toBe(1)
  expect(state.creates[0]).toMatchObject({ reasoningMode: 'fast' })
  await expect.poll(() => state.turns.at(-1)).toMatchObject({ reasoning: 'fast' })
})

test('추론을 조절할 수 없는 모델은 모델 메뉴에 추론을 보이지 않는다 @phone', async ({ page }) => {
  const catalogue = [
    model('local/flash', 'Mock · Flash', 'hybrid', 0, true),
    model('external/plain', 'Mock · Plain', 'external', 10, false),
  ]
  const state = await mockApp(page, undefined, { catalogue })
  state.sessions = [{
    id: sessionId, kind: 'chat', title: '직접 고른 모델', projectId: null, agentId: null,
    model: 'external/plain', artifactId: null, pinned: false,
    createdAt: now, updatedAt: now, messages: [], preview: null, messageCount: 0,
  }]
  await page.goto(`/s/${sessionId}`)
  await page.getByRole('button', { name: /Mock · Plain/ }).click()
  await expect(page.getByRole('menuitemradio', { name: /Flash/ })).toBeVisible()
  await expect(page.getByTestId('reasoning-modes')).toHaveCount(0)
})
