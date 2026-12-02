import { fileURLToPath } from 'node:url'
import { expect, test } from '@playwright/test'
import { composerFixture } from './composer-fixture'

/**
 * Dictation sends a long stretch of speech while the speaker goes on, and ends itself once
 * they stop. The microphone plays `fixtures/dictation.wav`: 3.5 s of voice, a 0.8 s pause,
 * 1 s of voice, then quiet.
 */

const recording = fileURLToPath(new URL('./fixtures/dictation.wav', import.meta.url))

test.use({
  permissions: ['microphone'],
  launchOptions: {
    args: [
      '--use-fake-ui-for-media-stream',
      '--use-fake-device-for-media-stream',
      `--use-file-for-fake-audio-capture=${recording}`,
    ],
  },
})

test('말하는 도중 앞 조각을 받아쓰고, 말이 끝나면 저절로 녹음을 끝내 순서대로 채운다', async ({ page }, testInfo) => {
  // A touch screen keeps the microphone in the 「+」 menu.
  test.skip(testInfo.project.name === 'tablet', 'desktop composer only')
  const { unexpected } = await composerFixture(page, testInfo)
  await page.route('**/api/auth/config', (route) => route.fulfill({ json: {
    brand: { name: 'KloudChat', logo: '' }, enabledKinds: ['chat'], privacy: { externalDataGuard: false },
    passwordResetEnabled: false, dictationEnabled: true,
  } }))
  const pieces: number[] = []
  await page.route('**/api/transcriptions', async (route) => {
    const first = pieces.push(route.request().postDataBuffer()?.length ?? 0) === 1
    // The first piece answers last: the box still keeps the spoken order.
    if (first) await new Promise((resolve) => setTimeout(resolve, 2500))
    await route.fulfill({ json: first ? { text: '오늘 날씨', seconds: 4 } : { text: '어때?', seconds: 1 } })
  })

  await page.goto('/')
  const box = page.getByRole('textbox').first()
  await expect(box).toBeVisible()
  await page.getByRole('button', { name: '말로 쓰기' }).click()
  await expect(page.getByRole('button', { name: '녹음 끝내기' })).toBeVisible()

  // The first stretch goes out at its pause, before the speaker has finished.
  await expect.poll(() => pieces.length, { timeout: 8_000 }).toBe(1)
  await expect(page.getByRole('button', { name: '녹음 끝내기' })).toBeVisible()
  // Quiet after the last words ends the recording without a click.
  await expect(page.getByRole('button', { name: '말로 쓰기' })).toBeVisible({ timeout: 8_000 })
  expect(pieces).toHaveLength(2)
  // 16 kHz 16-bit WAV: the last piece is about its 1 s of voice, not the quiet after it.
  expect(pieces[1]).toBeLessThan(32_000 * 2)
  await expect(box).toHaveValue('오늘 날씨 어때?')
  expect(unexpected).toEqual([])
})
