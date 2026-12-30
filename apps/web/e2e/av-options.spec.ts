import { expect, test } from '@playwright/test'
import { composerFixture } from './composer-fixture'

/** The audio surface: kind, voice and length, priced per call. */

const speech = {
  id: 'test/speech',
  label: 'Test · Speech',
  name: 'Speech',
  vendor: 'Test',
  provider: 'openrouter',
  dataBoundary: 'external',
  strictLocal: false,
  privacyOnly: false,
  modality: 'audio',
  kinds: ['av'],
  creditCost: 1,
  inputCreditCost: 0,
  creditPerCall: 500,
  supportsTools: false,
  description: '',
}

test('the audio surface opens on the admin default with its own options and price', async ({ page }, testInfo) => {
  await page.route('**/api/models', async (route) => {
    if (route.request().method() !== 'GET') {
      await route.fallback()
      return
    }
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        models: [speech],
        litellmAvailable: true,
        defaultChatModel: '',
        defaultModelByKind: { av: speech.id },
      }),
    })
  })
  await composerFixture(page, testInfo)
  await page.goto('/new/av')

  await page.getByRole('button', { name: /^만들기 옵션/ }).click()
  const menu = page.getByRole('menu', { name: '만들기 옵션' })
  await expect(menu.getByRole('menuitemradio', { name: /Speech/ })).toHaveAttribute('aria-checked', 'true')
  await expect(menu.getByText('예상 500 크레딧')).toBeVisible()
  await expect(menu.getByRole('menuitemradio', { name: '내레이션' })).toHaveAttribute('aria-checked', 'true')
  await expect(menu.getByRole('menuitemradio', { name: '30초' })).toHaveAttribute('aria-checked', 'true')
  await expect(menu.getByRole('group', { name: '목소리' })).toBeVisible()
  await menu.getByRole('menuitemradio', { name: '음악' }).click()
  await expect(menu.getByRole('group', { name: '목소리' })).toHaveCount(0)
  // no video anywhere on the surface
  await expect(page.getByText('동영상')).toHaveCount(0)
})
