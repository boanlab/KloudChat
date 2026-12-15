import { expect, test, type Page } from '@playwright/test'
import { chatId, composerFixture } from './composer-fixture'

/** 「읽어 주기」: a chat answer is read block by block; the text on the screen stays as it is. */

test.use({ serviceWorkers: 'block' })

const reply = [
  '네, 세 가지로 정리해 드릴게요.',
  '',
  '- 신청은 10월부터입니다.',
  '- 대상은 설립 7년 이내 기업입니다.',
  '',
  '| 항목 | 내용 |',
  '| --- | --- |',
  '| 규모 | 2억 원 |',
  '',
  '이상입니다.',
].join('\n')

const model = (id: string, kinds: string[], extra: Record<string, unknown> = {}) => ({
  id, label: id, name: id, vendor: 'Fixture', provider: 'fixture', kinds, modality: 'chat',
  dataBoundary: 'external', strictLocal: false, privacyOnly: false, creditCost: 1, inputCreditCost: 1,
  supportsTools: false, description: '', ...extra,
})

const qwen = model('strict-local/qwen3-tts', ['av'], {
  modality: 'audio', dataBoundary: 'self_hosted', strictLocal: true, speechEndpoint: true,
  voices: ['sohee', 'vivian'], creditCost: 0, creditPerCall: 0,
})

/** A silent clip, `seconds` long. */
function wav(seconds = 0.3): Buffer {
  const rate = 24_000
  const samples = Math.floor(rate * seconds)
  const buffer = Buffer.alloc(44 + samples * 2)
  buffer.write('RIFF', 0)
  buffer.writeUInt32LE(36 + samples * 2, 4)
  buffer.write('WAVEfmt ', 8)
  buffer.writeUInt32LE(16, 16)
  buffer.writeUInt16LE(1, 20)
  buffer.writeUInt16LE(1, 22)
  buffer.writeUInt32LE(rate, 24)
  buffer.writeUInt32LE(rate * 2, 28)
  buffer.writeUInt16LE(2, 32)
  buffer.writeUInt16LE(16, 34)
  buffer.write('data', 36)
  buffer.writeUInt32LE(samples * 2, 40)
  return buffer
}

type Speak = { text: string; voice: string; warm: boolean; spoken?: boolean; source?: string }

/** The model list, with or without the self-hosted voice, and the speech route that records what it is asked. */
async function stub(page: Page, { withVoice, seconds = 0.3 }: { withVoice: boolean; seconds?: number }) {
  const speaks: Speak[] = []
  await page.route('**/api/models', (route) => {
    if (route.request().method() !== 'GET') return route.fallback()
    return route.fulfill({ json: {
      litellmAvailable: true, defaultChatModel: 'fixture/model',
      defaults: { chat: 'fixture/model' }, defaultModelByKind: {},
      defaultAvModelByMode: withVoice ? { audio: qwen.id } : {},
      models: [model('fixture/model', ['chat', 'report', 'slides']), ...(withVoice ? [qwen] : [])],
      autoRouting: { enabled: false, available: false, reason: null, economyModelIds: [] },
    } })
  })
  await page.route('**/api/audio/speak', (route) => {
    speaks.push(route.request().postDataJSON() as Speak)
    return route.fulfill({ status: 200, contentType: 'audio/wav', body: wav(seconds) })
  })
  return { speaks }
}

test('답변의 「읽어 주기」를 누르면 블록 단위로 읽고, 다시 누르면 멈춘다', async ({ page }, testInfo) => {
  // Each clip lasts long enough to press 멈춤 while the first one plays.
  const { speaks } = await stub(page, { withVoice: true, seconds: 20 })
  const { unexpected } = await composerFixture(page, testInfo, { reply })
  await page.goto(`/s/${chatId}`)

  const read = page.getByRole('button', { name: '읽어 주기', exact: true })
  await expect(read).toHaveCount(1)
  await read.click()

  // The button turns into 멈춤 and the first block is asked for, with the words to put into speech.
  const stop = page.getByRole('button', { name: '멈춤', exact: true })
  await expect(stop).toBeVisible()
  await expect.poll(() => speaks.length).toBeGreaterThan(1)
  expect(speaks[0]).toMatchObject({ voice: 'sohee', spoken: true, source: '네, 세 가지로 정리해 드릴게요.' })
  // A list and a table are each one block, read in spoken words by the server.
  expect(speaks[1].source).toBe('- 신청은 10월부터입니다.\n- 대상은 설립 7년 이내 기업입니다.')
  await expect(page.getByTestId('read-aloud-status')).toHaveText('1/4')

  // The written answer is not touched.
  await expect(page.getByText('신청은 10월부터입니다.').first()).toBeVisible()

  const asked = speaks.length
  await stop.click()
  await expect(page.getByRole('button', { name: '읽어 주기', exact: true })).toHaveCount(1)
  await expect(page.getByTestId('read-aloud-status')).toHaveCount(0)
  await page.waitForTimeout(300)
  // Nothing more is voiced once it is stopped.
  expect(speaks.length).toBe(asked)
  expect(unexpected).toEqual([])
})

test('자체 음성 모델이 없으면 「읽어 주기」가 보이지 않는다', async ({ page }, testInfo) => {
  await stub(page, { withVoice: false })
  const { unexpected } = await composerFixture(page, testInfo, { reply })
  await page.goto(`/s/${chatId}`)
  await expect(page.getByText('네, 세 가지로 정리해 드릴게요.').first()).toBeVisible()
  await expect(page.getByRole('button', { name: '읽어 주기', exact: true })).toHaveCount(0)
  expect(unexpected).toEqual([])
})
