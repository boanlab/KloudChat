import { expect, test, type Page, type TestInfo } from '@playwright/test'
import { at } from './composer-fixture'
import { shellRead } from './shell-mocks'

/** System › 모델 (per-job model defaults, thinking) and 회원 가입 (monthly credits), on fixture data. */

const admin = {
  id: 'fixture-admin', email: 'admin@example.test', name: '관리자', role: 'admin', status: 'active',
  monthlyCredits: 1000, creditsUsed: 0, avatarColor: '#168267', allowedModels: [], createdAt: at,
  preferences: { autoMemory: false, showUsage: false, streamResponses: true },
}

const local27 = { id: 'local/qwen3.8-27b', label: 'Qwen · 27B', strictLocal: false }
const flash = { id: 'local/qwen3.8-flash', label: 'Qwen · Flash', strictLocal: false }
const external = { id: 'openai/gpt-x', label: 'OpenAI · GPT', strictLocal: false }

function roles(extra: Record<string, unknown>) {
  return {
    chat: 'local/qwen3.8-27b', report: '', slides: 'local/qwen3.8-27b', sheet: '', image: 'google/img', audio: '',
    selfHostedThinking: false, externalThinking: false, defaultMonthlyCredits: 500000,
    choices: {
      chat: [local27, flash, external], report: [local27, flash, external], slides: [local27, flash, external],
      sheet: [local27, flash, external], image: [{ id: 'google/img', label: 'Google · Image', strictLocal: false }], audio: [],
    },
    ...extra,
  }
}

function settings(modelRoles: Record<string, unknown>) {
  return {
    litellm: { baseUrl: 'http://litellm', baseUrlSource: 'environment', kloudllmBaseUrl: '', kloudllmBaseUrlEffective: 'http://kloudllm:8080', appKeySet: true, appKeyPreview: '…abcd',
      appKeySource: 'environment' },
    smtp: { host: '', port: '', security: 'starttls', username: '', from: '', appBaseUrl: '', passwordSet: false,
      passwordPreview: '', hostSource: 'environment', passwordResetEnabled: false },
    status: 'ok', brand: { name: 'KloudChat', logo: '' }, contact: { email: 'admin@example.test', source: 'admin' },
    google: { enabled: false, clientId: '', secretSet: false, redirectUri: '' },
    signup: { mode: 'approval', modeSource: 'database', domains: [], verifyEmail: false, verificationActive: false },
    enabledKinds: ['report', 'slides'],
    tools: { toolsBaseUrl: 'http://gateway:8080', features: [] },
    ocr: { enabled: true, mode: 'both', visionModel: '', maxPages: 300, modeInForce: 'both',
      visionModelInForce: '', engineConfigured: true, visionChoices: [] },
    modelRoles: roles(modelRoles),
    credits: { perUsd: 100000, budgetHeadroom: 0.2 },
    unpricedModels: [],
  }
}

async function adminFixture(page: Page, info: TestInfo) {
  const origin = new URL(String(info.project.use.baseURL)).origin
  const unexpected: string[] = []
  const puts: Record<string, string>[] = []
  let current = settings({})
  const resets: string[] = []
  const emptyPicks = { models: [], users: 0, conversations: 0, agents: 0, choosing: 0, lockedOut: 0 }
  const leftBehind = { ...emptyPicks, models: [
    { id: 'local/qwen3-32b', users: 3, conversations: 12, agents: 1 },
  ], users: 3, conversations: 12, agents: 1, choosing: 5, lockedOut: 0 }
  let picks = leftBehind
  page.on('pageerror', (error) => unexpected.push(`pageerror: ${error.message}`))
  await page.context().routeWebSocket('**/*', (socket) => socket.close())
  await page.context().route('**/*', async (route) => {
    const request = route.request()
    const url = new URL(request.url())
    if (url.origin !== origin) return route.abort('blockedbyclient')
    if (!url.pathname.startsWith('/api/')) return route.continue()
    const path = url.pathname.slice(4)
    const method = request.method()
    const json = (value: unknown, status = 200) => route.fulfill({ status, json: value })
    if (path === '/auth/refresh') return json({ accessToken: 'fixture-only', expiresIn: 3600, user: admin })
    if (method === 'GET' && path === '/auth/config') return json({ brand: { name: 'KloudChat', logo: '' },
      enabledKinds: ['chat', 'report', 'slides'], privacy: { externalDataGuard: false }, passwordResetEnabled: false,
      dictationEnabled: false })
    if (method === 'GET' && path === '/admin/settings') return json(current)
    if (method === 'PUT' && path === '/admin/settings') {
      const body = request.postDataJSON() as Record<string, string>
      puts.push(body)
      if (body.modelImage === 'openai/gpt-x') return json({ detail: 'model_image_invalid' }, 422)
      const next = roles({})
      current = settings({
        ...(body.modelChat !== undefined ? {
          chat: body.modelChat, report: body.modelReport, slides: body.modelSlides, sheet: body.modelSheet, image: body.modelImage,
          audio: body.modelAudio, selfHostedThinking: body.thinkingSelfHosted === '1',
          externalThinking: body.thinkingExternal === '1',
        } : {}),
        defaultMonthlyCredits: Number(body.defaultMonthlyCredits ?? next.defaultMonthlyCredits),
      })
      return json(current)
    }
    if (method === 'GET' && path === '/admin/model-picks') return json(picks)
    if (method === 'POST' && path === '/admin/model-picks/reset') {
      const { scope } = request.postDataJSON() as { scope: string }
      resets.push(scope)
      if (resets.length === 1) return json({ detail: 'model_catalogue_unavailable' }, 503)
      picks = { ...emptyPicks, choosing: 2 }
      return json({ ...picks, changed: { users: 3, conversations: 12, agents: 1 } })
    }
    if (method === 'GET' && path === '/credits') return json({ monthlyCredits: 1000, creditsUsed: 0, creditsRemaining: 1000 })
    if (method === 'GET' && path === '/models') return json({ litellmAvailable: true, defaultChatModel: '', models: [] })
    const shell = shellRead(method, path)
    if (shell) return route.fulfill(shell)
    if (method === 'GET' && ['/sessions', '/projects', '/agents', '/skills', '/connectors', '/artifacts', '/designs',
      '/design-templates', '/memory', '/connectors/store', '/tools'].includes(path)) {
      return json([])
    }
    if (method === 'GET' && path === '/artifacts/counts') return json({ counts: {}, total: 0 })
    unexpected.push(`${method} ${path}`)
    return json({ detail: 'Unmocked fixture request' }, 501)
  })
  return { unexpected, puts, resets }
}

test('the administrator decides which model does which job', { tag: '@phone' }, async ({ page }, info) => {
  const { unexpected, puts } = await adminFixture(page, info)
  await page.goto('/admin/system/models')
  const card = page.locator('[data-section="model-roles"]')
  await expect(card).toBeVisible({ timeout: 15_000 })
  // The system pages are links in a named menu: no tabs without tab behaviour.
  const menu = page.getByRole('navigation', { name: '시스템 메뉴' })
  await expect(menu.getByRole('link', { name: '모델', exact: true })).toHaveAttribute('aria-current', 'page')
  await expect(page.getByRole('tab')).toHaveCount(0)

  // The report default follows the chat default until one is chosen.
  const report = card.getByRole('combobox', { name: /^보고서 기본 모델/ })
  await expect(report).toHaveValue('')
  // Report, slides and sheet may follow chat; chat always names a model.
  await expect(report.locator('option')).toHaveText([
    '챗 기본 모델 사용', 'Qwen · 27B', 'Qwen · Flash', 'OpenAI · GPT',
  ])
  const chat = card.getByRole('combobox', { name: /^챗 기본 모델/ })
  await expect(chat.locator('option')).toHaveText([
    'Qwen · 27B', 'Qwen · Flash', 'OpenAI · GPT',
  ])
  await expect(card.getByRole('combobox', { name: /^슬라이드 기본 모델/ }).locator('option').first())
    .toHaveText('챗 기본 모델 사용')
  // The sheet default follows chat until one is chosen.
  const sheet = card.getByRole('combobox', { name: /^시트 기본 모델/ })
  await expect(sheet).toHaveValue('')
  await expect(sheet.locator('option').first()).toHaveText('챗 기본 모델 사용')
  // The picture default is always a named model: no empty choice.
  await expect(card.getByRole('combobox', { name: /^이미지 기본 모델/ }).locator('option')).toHaveText(['Google · Image'])
  // Helper work has no model of its own: it runs on the internal defaults.
  await expect(card.getByRole('combobox', { name: /^(제목·기억·요약|코드 작성)/ })).toHaveCount(0)

  await report.selectOption('local/qwen3.8-flash')
  await chat.selectOption('openai/gpt-x')
  await card.getByRole('switch', { name: '내부 모델 추론 사용' }).click()
  await card.getByRole('button', { name: '저장' }).click()
  await expect(card.getByText('저장했습니다')).toBeVisible()
  expect(puts.at(-1)).toEqual({
    modelChat: 'openai/gpt-x', modelReport: 'local/qwen3.8-flash', modelSlides: 'local/qwen3.8-27b', modelSheet: '',
    modelImage: 'google/img', modelAudio: '',
    thinkingSelfHosted: '1', thinkingExternal: '0',
  })
  await expect(card.getByRole('switch', { name: '내부 모델 추론 사용' }))
    .toHaveAttribute('aria-checked', 'true')
  await expect(chat).toHaveValue('openai/gpt-x')

  // The card fits a phone width.
  const box = await card.boundingBox()
  expect(box && box.x + box.width).toBeLessThanOrEqual(page.viewportSize()!.width)
  expect(unexpected).toEqual([])
})

test('the 모델 page shows it is loading until the settings answer', async ({ page }, info) => {
  const { unexpected } = await adminFixture(page, info)
  let release: () => void = () => undefined
  const held = new Promise<void>((resolve) => (release = resolve))
  await page.route('**/api/admin/settings', async (route) => {
    await held
    await route.fallback()
  })
  await page.goto('/admin/system/models')
  await expect(page.getByRole('main').getByRole('status')).toContainText('불러오는 중…', { timeout: 15_000 })
  release()
  await expect(page.locator('[data-section="model-roles"]')).toBeVisible()
  expect(unexpected).toEqual([])
})

test('a refused model is named in words', async ({ page }, info) => {
  const { unexpected } = await adminFixture(page, info)
  await page.goto('/admin/system/models')
  const card = page.locator('[data-section="model-roles"]')
  await expect(card).toBeVisible({ timeout: 15_000 })
  // The server is the authority: a model the list never offered is refused in words.
  const image = card.getByRole('combobox', { name: /^이미지 기본 모델/ })
  await image.evaluate((select: HTMLSelectElement) => {
    const option = document.createElement('option')
    option.value = 'openai/gpt-x'
    option.textContent = 'forged'
    select.append(option)
  })
  await image.selectOption('openai/gpt-x')
  await card.getByRole('button', { name: '저장' }).click()
  await expect(card.getByRole('alert')).toHaveText('이 작업에 사용할 수 없는 모델입니다. 목록에서 다른 모델을 선택하세요.')
  expect(unexpected).toEqual([])
})

test('a new account’s monthly credits are set with signup', async ({ page }, info) => {
  const { unexpected, puts } = await adminFixture(page, info)
  await page.goto('/admin/system/signup')
  const credits = page.getByRole('spinbutton', { name: /^새 계정의 월 크레딧/ })
  await expect(credits).toHaveValue('500000', { timeout: 15_000 })
  await expect(page.getByText(/크레딧\(약 5달러\)/)).toBeVisible()
  await credits.fill('1000000')
  await page.getByRole('button', { name: '저장' }).click()
  await expect.poll(() => puts.at(-1)?.defaultMonthlyCredits).toBe('1000000')
  expect(puts.at(-1)).toMatchObject({ signupMode: 'approval', defaultMonthlyCredits: '1000000' })
  expect(unexpected).toEqual([])
})

test('a settings fetch that fails says so on every tab, and 다시 시도 reads it again', async ({ page }, info) => {
  const { unexpected } = await adminFixture(page, info)
  let fail = true
  await page.route('**/api/admin/settings', async (route) => {
    if (fail && route.request().method() === 'GET') return route.fulfill({ status: 503, json: { detail: 'unavailable' } })
    await route.fallback()
  })
  await page.goto('/admin/system')
  // Our API unreached: neither 「확인하는 중」 forever nor a LiteLLM verdict.
  const status = page.getByTestId('proxy-status')
  await expect(status).toHaveText('설정을 불러오지 못해 LiteLLM 연결 상태를 확인할 수 없습니다', { timeout: 15_000 })
  await expect(page.getByText('설정을 불러오지 못했습니다. 잠시 뒤 다시 시도하세요.')).toBeVisible()
  await expect(page.getByTestId('proxy-checked-at')).toHaveCount(0)

  // Another tab: the same notice, no endless loader.
  const menu = page.getByRole('navigation', { name: '시스템 메뉴' })
  await menu.getByRole('link', { name: '모델', exact: true }).click()
  const notice = page.getByTestId('settings-fetch-failed')
  await expect(notice).toContainText('설정을 불러오지 못해 이 화면을 표시할 수 없습니다.')
  await expect(page.getByText('불러오는 중…')).toHaveCount(0)

  fail = false
  await notice.getByRole('button', { name: '다시 시도' }).click()
  await expect(page.locator('[data-section="model-roles"]')).toBeVisible()
  await expect(notice).toHaveCount(0)
  await menu.getByRole('link', { name: '프록시', exact: true }).click()
  await expect(status).toHaveText('LiteLLM에 연결되어 있습니다')
  await expect(page.getByTestId('proxy-checked-at')).toContainText('마지막 확인')
  expect(unexpected).toEqual([])
})

test('a refused settings retry on the proxy tab keeps the error and the retry', { tag: '@phone' }, async ({ page }, info) => {
  const { unexpected } = await adminFixture(page, info)
  await page.route('**/api/admin/settings', (route) =>
    route.request().method() === 'GET' ? route.fulfill({ status: 503, json: { detail: 'unavailable' } }) : route.fallback())
  await page.goto('/admin/system')
  const retry = page.getByRole('button', { name: '다시 시도' })
  await expect(retry).toBeVisible({ timeout: 15_000 })
  await retry.click()
  await expect(page.getByTestId('proxy-status')).toHaveText('설정을 불러오지 못해 LiteLLM 연결 상태를 확인할 수 없습니다')
  await expect(retry).toBeEnabled()
  // Fits a phone width.
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(page.viewportSize()!.width)
  expect(unexpected).toEqual([])
})

test('a failed connection test and a failed revert are said, not dropped', async ({ page }, info) => {
  const { unexpected } = await adminFixture(page, info)
  await page.route('**/api/admin/settings/test', (route) => route.fulfill({ status: 500, json: { detail: 'boom' } }))
  await page.goto('/admin/system')
  await expect(page.getByTestId('proxy-status')).toHaveText('LiteLLM에 연결되어 있습니다', { timeout: 15_000 })
  await expect(page.getByTestId('proxy-checked-at')).toContainText('마지막 확인')

  await page.getByRole('button', { name: '연결 테스트' }).click()
  await expect(page.getByText('연결을 확인하지 못했습니다. 잠시 뒤 다시 시도하세요.')).toBeVisible()
  await expect(page.getByRole('button', { name: '연결 테스트' })).toBeEnabled()

  await page.route('**/api/admin/settings', (route) =>
    route.request().method() === 'PUT' ? route.fulfill({ status: 500, json: { detail: 'boom' } }) : route.fallback())
  await page.getByRole('button', { name: '환경 변수 값으로 되돌리기' }).click()
  await expect(page.getByText('환경 변수 값으로 되돌리지 못했습니다. 잠시 뒤 다시 시도하세요.')).toBeVisible()
  expect(unexpected).toEqual([])
})

test('an unsaved proxy address asks before a link leaves it: 머물기 keeps it, 버리고 이동 leaves', async ({ page }, info) => {
  const { unexpected } = await adminFixture(page, info)
  await page.goto('/admin/system')
  const address = page.getByRole('textbox', { name: /^LiteLLM 주소/ })
  // the address in force is a placeholder: only a saved override fills the box
  await expect(address).toHaveAttribute('placeholder', 'http://litellm', { timeout: 15_000 })
  await expect(address).toHaveValue('')
  await address.fill('http://elsewhere:4000')

  const menu = page.getByRole('navigation', { name: '시스템 메뉴' })
  const confirm = page.getByRole('dialog', { name: '저장하지 않은 변경 내용이 있습니다' })
  await menu.getByRole('link', { name: '메일', exact: true }).click()
  // One question, not the tab's and the app's both.
  await expect(confirm).toHaveCount(1)
  await confirm.getByRole('button', { name: '계속 편집' }).click()
  await expect(page).toHaveURL(/\/admin\/system$/)
  await expect(address).toHaveValue('http://elsewhere:4000')

  await menu.getByRole('link', { name: '메일', exact: true }).click()
  await confirm.getByRole('button', { name: '버리고 이동' }).click()
  await expect(page).toHaveURL(/\/admin\/system\/mail$/)
  await expect(confirm).toHaveCount(0)

  // Back with nothing typed: a link leaves without asking.
  await menu.getByRole('link', { name: '프록시', exact: true }).click()
  await expect(address).toHaveValue('')
  await menu.getByRole('link', { name: '메일', exact: true }).click()
  await expect(page).toHaveURL(/\/admin\/system\/mail$/)
  await expect(confirm).toHaveCount(0)
  expect(unexpected).toEqual([])
})

test('choices left on a model the gateway dropped are listed and reset to the defaults', { tag: '@phone' }, async ({ page }, info) => {
  const { unexpected, resets } = await adminFixture(page, info)
  await page.goto('/admin/system/models')
  const card = page.locator('[data-section="model-picks"]')
  await expect(card.getByRole('listitem')).toHaveText(/local\/qwen3-32b.*사용자 3명 · 대화 12개 · 에이전트 1개/)
  const reset = card.getByRole('button', { name: '없어진 모델만 재설정' })
  const confirm = async () => {
    await reset.click()
    await page.getByRole('dialog').getByRole('button', { name: '재설정', exact: true }).click()
  }
  // The gateway does not answer: said so, and the list stays.
  await confirm()
  await expect(card.getByRole('alert')).toContainText('모델 목록을 불러오지 못해')
  await expect(card.getByRole('listitem')).toHaveCount(1)
  await confirm()
  await expect(card.getByRole('status')).toHaveText('재설정했습니다: 사용자 3명 · 대화 12개 · 에이전트 1개')
  await expect(card.getByText('없어진 모델이 저장된 곳이 없습니다.')).toBeVisible()
  await expect(reset).toBeDisabled()
  // Everyone's own choices can still be cleared.
  await expect(card.getByRole('button', { name: '모든 사용자 재설정' })).toBeEnabled()
  expect(resets).toEqual(['unavailable', 'unavailable'])
  const box = await card.boundingBox()
  expect(box!.x + box!.width).toBeLessThanOrEqual(page.viewportSize()!.width)
  expect(unexpected).toEqual([])
})
