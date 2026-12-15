import { expect, test, type Page, type TestInfo } from '@playwright/test'
import deck from './fixtures/presentation-deck.json' with { type: 'json' }
import { shellRead } from './shell-mocks'

test.use({ serviceWorkers: 'block' })

const sessionId = '11111111111111111111111111111111'
const artifactId = '22222222222222222222222222222222'
const at = '2026-09-08T00:00:00.000Z'

async function fixture(page: Page, testInfo: TestInfo, html = false) {
  const origin = new URL(String(testInfo.project.use.baseURL)).origin
  expect(['localhost', '127.0.0.1']).toContain(new URL(origin).hostname)
  const unexpected: string[] = []
  await page.context().routeWebSocket('**/*', (socket) => {
    // Vite's same-origin development channel is not an application API.
    const url = new URL(socket.url())
    if (url.origin === origin.replace(/^http/, 'ws') && url.pathname === '/') {
      socket.connectToServer()
      return
    }
    unexpected.push('unexpected WebSocket')
    socket.close()
  })
  const title = html ? 'HTML presentation fixture' : deck.title
  const data = html ? { kind: 'html', content: '<!doctype html><html><head><style>body{margin:0;background:#fff;color:#111;font:16px sans-serif}.slide{box-sizing:border-box;padding:12px}h1{font-size:18px;margin:0}</style></head><body><section class="slide"><h1>A</h1><p>First</p></section><section class="slide"><h1>B</h1><p>Second</p></section></body></html>' } : deck.data
  const artifact = { id: artifactId, title, data, kind: data.kind, version: 1,
    partial: false, sessionId, projectId: null, createdAt: at, updatedAt: at }
  const session = { id: sessionId, title, kind: 'slides', model: 'fixture/base', routingMode: 'manual',
    projectId: null, agentId: null, artifactId, pinned: false, messages: [], messageCount: 0,
    made: null, createdAt: at, updatedAt: at }
  await page.context().route('**/*', async (route) => {
    const request = route.request()
    const url = new URL(request.url())
    if (url.origin !== origin) {
      unexpected.push(`external ${url.origin}`)
      return route.abort('blockedbyclient')
    }
    if (!url.pathname.startsWith('/api/')) return route.continue()
    const path = url.pathname.slice(4)
    const method = request.method()
    if (method === 'POST' && path === '/auth/refresh') return route.fulfill({ json: { accessToken: 'fixture-only', expiresIn: 3600,
      user: { id: 'fixture-user', name: 'Presentation fixture', email: 'fixture@example.test', role: 'user',
        status: 'active', monthlyCredits: 1000, creditsUsed: 0, avatarColor: '#168267', allowedModels: [],
        createdAt: at, preferences: { autoMemory: false, showUsage: false, streamResponses: true } } } })
    if (method === 'GET' && path === '/auth/config') return route.fulfill({ json: { brand: { name: 'KloudChat', logo: '' },
      enabledKinds: ['chat', 'slides'], privacy: { externalDataGuard: false }, passwordResetEnabled: false,
      dictationEnabled: false } })
    if (method === 'GET' && path === '/models') return route.fulfill({ json: { models: [{ id: 'fixture/base', label: 'Fixture',
      name: 'Fixture', vendor: 'Fixture', provider: 'fixture', kinds: ['chat', 'slides'], modality: 'chat',
      dataBoundary: 'external', creditCost: 1, inputCreditCost: 1, supportsTools: true, contextWindow: 64000 }],
      defaultChatModel: 'fixture/base', litellmAvailable: false, autoRouting: { enabled: false, available: false } } })
    if (method === 'GET' && path === '/credits') return route.fulfill({ json: { monthlyCredits: 1000, creditsUsed: 0, creditsRemaining: 1000 } })
    if (method === 'GET' && path === '/sessions') return route.fulfill({ json: [session] })
    if (method === 'GET' && path === `/sessions/${sessionId}`) return route.fulfill({ json: session })
    if (method === 'GET' && path === '/artifacts') return route.fulfill({ json: [artifact] })
    if (method === 'GET' && path === `/artifacts/${artifactId}`) return route.fulfill({ json: artifact })
    if (method === 'POST' && path === `/artifacts/${artifactId}/deck-overflow`) return route.fulfill({ json: [] })
    if (method === 'GET' && path === '/artifacts/counts') return route.fulfill({ json: { counts: { [data.kind]: 1 }, total: 1 } })
    const shell = shellRead(method, path)
    if (shell) return route.fulfill(shell)
    if (method === 'GET' && [`/sessions/${sessionId}/messages`, `/sessions/${sessionId}/jobs`, '/projects',
      '/skills', '/memory', '/agents', '/tools', '/connectors', '/connectors/store', '/jobs',
      '/designs', '/design-templates', '/shares'].includes(path)) return route.fulfill({ json: [] })
    unexpected.push(`${method} ${path}`)
    return route.abort('blockedbyclient')
  })
  await page.goto(`/s/${sessionId}?artifact=${artifactId}`)
  await page.getByRole('button', { name: '발표', exact: true }).click()
  await expect(page.getByRole('dialog', { name: '발표 모드', exact: true })).toBeVisible()
  await page.evaluate(() => document.fonts.ready)
  return unexpected
}

const dialog = (page: Page) => page.getByRole('dialog', { name: '발표 모드', exact: true })
const button = (page: Page, name: string) => dialog(page).getByRole('button', { name, exact: true })

async function expectControlsFit(page: Page) {
  const fits = await dialog(page).locator('button').evaluateAll((buttons) => buttons.map((element) => {
    const r = element.getBoundingClientRect()
    const hit = document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2)
    return { label: element.getAttribute('aria-label') ?? element.textContent,
      fits: r.x >= 0 && r.y >= 0 && r.right <= innerWidth && r.bottom <= innerHeight,
      hit: hit === element || element.contains(hit) }
  }))
  expect(fits.filter((entry) => !entry.fits || !entry.hit)).toEqual([])
}

test('HTML presentation keeps its sandboxed frame and shared controls', async ({ page }, testInfo) => {
  const unexpected = await fixture(page, testInfo, true)
  const frame = () => dialog(page).frameLocator('iframe')
  await expect(dialog(page).locator('iframe')).toHaveAttribute('sandbox', 'allow-scripts')
  await expect(frame().locator('section.slide')).toHaveCount(1)
  await expect(frame().getByRole('heading', { name: 'A', exact: true })).toBeVisible()
  await expect(frame().getByRole('heading', { name: 'A', exact: true })).toBeInViewport()
  await expect(button(page, '이전 장')).toBeDisabled()
  await expect(button(page, '노트 (N)')).toHaveCount(0)
  await expectControlsFit(page)
  await button(page, '다음 장').click()
  await expect(frame().getByRole('heading', { name: 'B', exact: true })).toBeVisible()
  await expect(button(page, '다음 장')).toBeDisabled()
  await button(page, '장 목록').click()
  await button(page, '1번 장').click()
  await button(page, '장 목록').click()
  await expect(frame().getByRole('heading', { name: 'A', exact: true })).toBeVisible()
  await button(page, '전체 화면').click()
  await expect.poll(() => page.evaluate(() => !!document.fullscreenElement)).toBe(true)
  await expect(frame().getByText('First', { exact: true })).toBeVisible()
  await expect(frame().getByText('First', { exact: true })).toBeInViewport()
  await expectControlsFit(page)
  await button(page, '전체 화면 끝내기').click()
  await expect.poll(() => page.evaluate(() => !!document.fullscreenElement)).toBe(false)
  await button(page, '발표 끝내기').click()
  await expect(dialog(page)).toHaveCount(0)
  expect(unexpected).toEqual([])
})
