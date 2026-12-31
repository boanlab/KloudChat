/** Published terms: agreed to at sign-up, readable signed out, edited and published by an administrator. */
import { expect, test, type Page, type TestInfo } from '@playwright/test'

test.use({ serviceWorkers: 'block' })
const at = '2026-10-05T00:00:00.000Z'
const admin = { id: 'admin-1', name: '관리자', email: 'admin@example.test', role: 'admin', status: 'active',
  monthlyCredits: 1000, creditsUsed: 0, avatarColor: '#168267', allowedModels: [], createdAt: at,
  preferences: { autoMemory: false, showUsage: false, streamResponses: true } }

async function app(page: Page, testInfo: TestInfo, signedIn: boolean, agreementsDue: object[] = []) {
  const origin = new URL(String(testInfo.project.use.baseURL)).origin
  const sent: { path: string; body: Record<string, unknown> }[] = []
  const editor = (kind: string, more = {}) => ({ kind, agree: kind === 'terms', bodyKo: `## 목적\n\n【기관명】의 ${kind} 문서입니다. 문의: 【기관명】`,
    bodyEn: '', effectiveOn: null, source: 'starter', draftSavedAt: null, versions: [], ...more })
  await page.context().route('**/*', async (route) => {
    const url = new URL(route.request().url())
    if (url.origin !== origin) return route.abort('blockedbyclient')
    if (!url.pathname.startsWith('/api/')) return route.continue()
    const path = url.pathname.slice(4)
    const method = route.request().method()
    if (method === 'POST' && (path === '/auth/signup' || path.startsWith('/admin/legal'))) {
      const body = route.request().postDataJSON()
      sent.push({ path, body })
      if (path === '/auth/signup') return route.fulfill({ status: 409, json: { detail: 'email_unavailable' } })
      const version = { version: 1, effectiveOn: body.effectiveOn, publishedAt: at, state: 'current', bodyKo: body.bodyKo, bodyEn: '' }
      return route.fulfill({ json: editor('privacy', { ...body, effectiveOn: null, source: 'published', versions: [version] }) })
    }
    if (path === '/auth/me/agreements') {
      sent.push({ path, body: route.request().postDataJSON() })
      return route.fulfill({ json: { user: admin, agreementsDue: [] } })
    }
    if (path === '/auth/refresh') return signedIn
      ? route.fulfill({ json: { accessToken: 'fixture', expiresIn: 3600, user: admin, agreementsDue } })
      : route.fulfill({ status: 204 })
    if (path === '/auth/me') return route.fulfill({ json: admin })
    if (path === '/auth/config') return route.fulfill({ json: { brand: { name: 'KloudChat', logo: '' }, enabledKinds: ['chat'],
      privacy: { externalDataGuard: false }, passwordResetEnabled: false, dictationEnabled: false,
      signup: { mode: 'open', domains: [], emailVerification: false, available: true },
      legal: [{ kind: 'privacy', version: 2, agree: false }, { kind: 'terms', version: 3, agree: true }] } })
    if (path === '/legal/terms') return route.fulfill({ json: { kind: 'terms', version: 3, effectiveOn: '2027-01-07', publishedAt: at,
      state: 'current', bodyKo: '## 제1조 (목적)\n\n이용 조건을 정합니다.', bodyEn: '',
      versions: [{ version: 3, effectiveOn: '2027-01-07', publishedAt: at, state: 'current' }] } })
    if (path === '/admin/legal') return route.fulfill({ json: { today: '2026-12-31',
      documents: ['privacy', 'terms', 'collection', 'ai'].map((kind) => editor(kind)) } })
    if (path === '/models') return route.fulfill({ json: { models: [], defaultChatModel: '', litellmAvailable: false } })
    if (path === '/credits') return route.fulfill({ json: { monthlyCredits: 1000, creditsUsed: 0, creditsRemaining: 1000 } })
    if (path === '/artifacts/counts') return route.fulfill({ json: { counts: {}, total: 0 } })
    if (method === 'GET') return route.fulfill({ json: [] })
    return route.fulfill({ status: 404, json: { detail: 'not_found' } })
  })
  return sent
}

test('sign-up asks for agreement to the published terms and sends the version agreed to', async ({ page }, testInfo) => {
  const sent = await app(page, testInfo, false)
  await page.goto('/')
  await page.getByRole('button', { name: '가입하기' }).first().click()
  await page.getByLabel('이름').fill('홍길동')
  await page.getByLabel('이메일').fill('new@example.test')
  await page.getByRole('textbox', { name: /^비밀번호/ }).fill('long-enough-password')
  const submit = page.locator('form').getByRole('button', { name: '가입하기' })
  await submit.click()
  await expect(page.getByRole('alert')).toHaveText('약관을 확인하고 동의해야 가입할 수 있습니다.')
  expect(sent).toEqual([])

  await page.getByRole('checkbox', { name: /이용약관에 동의합니다/ }).check()
  await submit.click()
  await expect.poll(() => sent.length).toBe(1)
  expect(sent[0].body.agreed).toEqual({ terms: 3 })

  const [opened] = await Promise.all([page.waitForEvent('popup'), page.getByRole('link', { name: '이용약관 보기' }).click()])
  await expect(opened.getByRole('heading', { name: '제1조 (목적)' })).toBeVisible()
  await expect(opened.getByText('2027년 1월 7일')).toBeVisible()
})

test('an administrator fills the blanks of a draft and publishes it', async ({ page }, testInfo) => {
  const sent = await app(page, testInfo, true)
  await page.goto('/admin/system/legal')
  const publish = page.getByRole('button', { name: '게시', exact: true })
  await expect(publish).toBeDisabled()
  await page.getByRole('textbox', { name: '기관명' }).fill('한빛대학교')
  await page.getByRole('button', { name: '채우기' }).click()
  await expect(page.getByRole('textbox', { name: '개인정보 처리방침 본문' })).toHaveValue(/한빛대학교의 privacy 문서입니다. 문의: 한빛대학교/)
  await publish.click()
  await page.getByRole('dialog').getByRole('button', { name: '게시', exact: true }).click()
  await expect(page.getByText('게시했습니다.')).toBeVisible()
  expect(sent[0].path).toBe('/admin/legal/privacy/publish')
  expect(sent[0].body).toMatchObject({ effectiveOn: '2026-12-31', askAgain: true })
  await expect(page.getByRole('button', { name: '게시 중지' })).toBeVisible()
})

test('revised terms are agreed to before the app opens, on the address asked for', async ({ page }, testInfo) => {
  const sent = await app(page, testInfo, true, [{ kind: 'terms', version: 4, revised: true }])
  await page.goto('/settings')
  await expect(page.getByRole('heading', { name: '약관이 변경되었습니다' })).toBeVisible()
  await expect(page.getByRole('navigation', { name: '설정 메뉴' })).toHaveCount(0)
  await page.getByRole('button', { name: '동의하고 계속' }).click()
  await expect(page.getByRole('alert')).toHaveText('모든 항목에 동의해야 계속할 수 있습니다.')
  await page.getByRole('checkbox', { name: /이용약관에 동의합니다/ }).check()
  await page.getByRole('button', { name: '동의하고 계속' }).click()
  await expect(page.getByRole('navigation', { name: '설정 메뉴' })).toBeVisible()
  expect(sent).toEqual([{ path: '/auth/me/agreements', body: { agreed: { terms: 4 } } }])
})

test('an important announcement sits above every screen until closed, and stays in the list', async ({ page }, testInfo) => {
  await app(page, testInfo, true)
  const read: string[][] = []
  const row = { id: 'a1', titleKo: '1월 5일 새벽 점검', titleEn: '', bodyKo: '**2시간** 동안 중단됩니다.', bodyEn: '',
    important: true, startsOn: '2026-12-31', unread: true, bar: true }
  await page.route('**/api/announcements', (route) => route.fulfill({ json: [read.length ? { ...row, unread: false, bar: false } : row] }))
  await page.route('**/api/announcements/read', (route) => {
    read.push(route.request().postDataJSON().ids)
    return route.fulfill({ status: 204 })
  })
  await page.goto('/projects')
  const bar = page.getByRole('complementary', { name: '중요 공지' })
  await expect(bar).toContainText('1월 5일 새벽 점검')
  await bar.getByRole('button', { name: '공지 닫기' }).click()
  await expect(bar).toHaveCount(0)
  expect(read).toEqual([['a1']])
  await page.goto('/announcements')
  await page.getByRole('button', { name: /1월 5일 새벽 점검/ }).click()
  await expect(page.getByText('2시간')).toBeVisible()
})
