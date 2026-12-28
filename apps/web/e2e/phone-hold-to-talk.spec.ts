import { expect, test, type Page, type TestInfo } from '@playwright/test'
import { composerFixture } from './composer-fixture'

/**
 * A phone has no space bar to hold: with nothing typed, the send button's place holds a large microphone.
 * Held, it listens until let go and fills the box; a tap listens until a second tap. Neither sends.
 */

test.use({
  viewport: { width: 390, height: 844 },
  hasTouch: true,
  permissions: ['microphone'],
  launchOptions: { args: ['--use-fake-ui-for-media-stream', '--use-fake-device-for-media-stream'] },
})

async function phoneComposer(page: Page, testInfo: TestInfo, { quiet = false } = {}) {
  const fixture = await composerFixture(page, testInfo)
  await page.route('**/api/auth/config', (route) => route.fulfill({ json: {
    brand: { name: 'KloudChat', logo: '' }, enabledKinds: ['chat'], privacy: { externalDataGuard: false },
    passwordResetEnabled: false, dictationEnabled: true,
  } }))
  const heard: number[] = []
  await page.route('**/api/transcriptions', (route) => {
    heard.push(route.request().postDataBuffer()?.length ?? 0)
    // A quiet recording: the server finds nothing said and does not ask Whisper.
    if (quiet) return route.fulfill({ status: 422, json: { detail: '인식된 음성이 없습니다.' } })
    return route.fulfill({ json: { text: '오늘 날씨 어때?', seconds: 2 } })
  })
  await page.goto('/')
  const box = page.getByRole('textbox', { name: '프롬프트 입력' })
  await expect(box).toBeVisible()
  return { ...fixture, heard, box, mic: page.getByTestId('phone-mic') }
}

test('누르고 있는 동안 듣고, 손을 떼면 받아 적되 보내지 않는다', { tag: '@phone' }, async ({ page }, testInfo) => {
  const { unexpected, sends, heard, box, mic } = await phoneComposer(page, testInfo)
  await expect(page.getByRole('button', { name: '전송' })).toHaveCount(0)
  // The send button's size, a full touch target.
  const size = await mic.boundingBox()
  expect(size?.width).toBeGreaterThanOrEqual(44)
  expect(size?.height).toBeGreaterThanOrEqual(44)

  await mic.hover()
  await page.mouse.down()
  await expect(mic).toHaveAttribute('aria-pressed', 'true')
  await expect(box).toHaveAttribute('placeholder', '손을 떼면 텍스트로 입력됩니다.')
  await page.waitForTimeout(1200)
  await page.mouse.up()

  await expect(box).toHaveValue('오늘 날씨 어때?')
  expect(heard).toHaveLength(1)
  // Something to send: the send button is back, and nothing went out.
  await expect(page.getByRole('button', { name: '전송' })).toBeVisible()
  await expect(mic).toHaveCount(0)
  expect(sends).toEqual([])
  expect(unexpected).toEqual([])
})

test('짧게 누르면 다시 누를 때까지 듣는다', { tag: '@phone' }, async ({ page }, testInfo) => {
  const { unexpected, sends, heard, box, mic } = await phoneComposer(page, testInfo)

  await mic.click()
  await expect(mic).toHaveAttribute('aria-pressed', 'true')
  await expect(box).toHaveAttribute('placeholder', '다시 누르면 끝납니다.')
  await page.waitForTimeout(1200)
  // Still listening after the tap was let go.
  await expect(mic).toHaveAttribute('aria-pressed', 'true')
  expect(heard).toEqual([])

  await mic.click()
  await expect(box).toHaveValue('오늘 날씨 어때?')
  expect(heard).toHaveLength(1)
  expect(sends).toEqual([])
  expect(unexpected).toEqual([])
})

test('아무 말도 없으면 입력창은 비어 있고, 들린 말이 없다고 알린다', { tag: '@phone' }, async ({ page }, testInfo) => {
  const { unexpected, sends, heard, box, mic } = await phoneComposer(page, testInfo, { quiet: true })

  await mic.hover()
  await page.mouse.down()
  await expect(mic).toHaveAttribute('aria-pressed', 'true')
  await page.waitForTimeout(1200)
  await page.mouse.up()

  await expect(page.getByRole('alert').filter({ hasText: '음성이 인식되지 않았습니다' })).toBeVisible()
  await expect(box).toHaveValue('')
  expect(heard).toHaveLength(1)
  expect(sends).toEqual([])
  expect(unexpected.filter((u) => !/transcriptions/.test(String(u)))).toEqual([])
})
