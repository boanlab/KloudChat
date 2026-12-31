import { expect, test, type TestInfo, type Page } from '@playwright/test'

test.use({ serviceWorkers: 'block' })
const at = '2026-10-05T00:00:00.000Z'
const member = { id: 'member-1', name: '새 사용자', email: 'new@example.test', role: 'user', status: 'active',
  monthlyCredits: 1000, creditsUsed: 0, avatarColor: '#168267', allowedModels: [], createdAt: at,
  preferences: { autoMemory: false, showUsage: false, streamResponses: true } }

async function signedOutApp(page: Page, testInfo: TestInfo, kinds = ['chat'], over: object = {}) {
  const origin = new URL(String(testInfo.project.use.baseURL)).origin
  let signedIn = false
  let account: typeof member & { mustChangePassword?: boolean } = { ...member, ...over }
  await page.context().route('**/*', async (route) => {
    const url = new URL(route.request().url())
    if (url.origin !== origin) return route.abort('blockedbyclient')
    if (!url.pathname.startsWith('/api/')) return route.continue()
    const path = url.pathname.slice(4)
    const method = route.request().method()
    if (path === '/auth/refresh') return signedIn
      ? route.fulfill({ json: { accessToken: 'fixture', expiresIn: 3600, user: account } })
      : route.fulfill({ status: 401, json: { detail: 'not_authenticated' } })
    if (method === 'POST' && path === '/auth/login') {
      signedIn = true
      return route.fulfill({ json: { accessToken: 'fixture', expiresIn: 3600, user: account } })
    }
    if (method === 'POST' && path === '/auth/password') {
      account = { ...account, mustChangePassword: false }
      return route.fulfill({ status: 204 })
    }
    if (path === '/auth/me') return route.fulfill({ json: account })
    if (path === '/auth/config') return route.fulfill({ json: { brand: { name: 'KloudChat', logo: '' },
      enabledKinds: kinds, privacy: { externalDataGuard: false }, passwordResetEnabled: false, dictationEnabled: false, googleSignIn: true } })
    if (path === '/models') return route.fulfill({ json: { models: [], defaultChatModel: '', litellmAvailable: false } })
    if (path === '/credits') return route.fulfill({ json: { monthlyCredits: 1000, creditsUsed: 0, creditsRemaining: 1000 } })
    if (path === '/artifacts/counts') return route.fulfill({ json: { counts: {}, total: 0 } })
    if (method === 'GET') return route.fulfill({ json: [] })
    return route.fulfill({ status: 404, json: { detail: 'not_found' } })
  })
}

test('a member signing in on an admin address lands at home, not on 권한 없음', async ({ page }, testInfo) => {
  await signedOutApp(page, testInfo)
  // The tab an admin left on the users page after approving this account.
  await page.goto('/admin/users')
  await page.getByLabel('이메일').fill(member.email)
  await page.getByRole('textbox', { name: /^비밀번호/ }).fill('long-enough-password')
  await page.getByRole('button', { name: '로그인', exact: true }).last().click()
  await expect(page).toHaveURL(/\/$/, { timeout: 15_000 })
  await expect(page.getByText(/관리자 권한이 필요한/)).toHaveCount(0)
})

test('the surfaces this workspace switched on show on home right after signing in', async ({ page }, testInfo) => {
  await signedOutApp(page, testInfo, ['chat', 'report', 'slides', 'image', 'av'])
  await page.goto('/')
  await page.getByLabel('이메일').fill(member.email)
  await page.getByRole('textbox', { name: /^비밀번호/ }).fill('long-enough-password')
  await page.getByRole('button', { name: '로그인', exact: true }).last().click()
  await expect(page.getByRole('group', { name: '만들 항목' }).getByRole('button'))
    .toHaveText(['챗', '보고서', '슬라이드'])
})

test('a password an administrator set is changed before the app opens', async ({ page }, testInfo) => {
  await signedOutApp(page, testInfo, ['chat'], { mustChangePassword: true })
  await page.goto('/')
  await page.getByLabel('이메일').fill(member.email)
  await page.getByRole('textbox', { name: /^비밀번호/ }).fill('handed-over-pass')
  await page.getByRole('button', { name: '로그인', exact: true }).last().click()
  await expect(page.getByRole('heading', { level: 1, name: '새 비밀번호를 정해 주세요' })).toBeVisible()
  await page.getByRole('textbox', { name: /^지금 비밀번호/ }).fill('handed-over-pass')
  await page.getByRole('textbox', { name: /^새 비밀번호\*?$|^새 비밀번호 \*|^새 비밀번호(?! 확인)/ }).first().fill('only-i-know-this')
  await page.getByRole('textbox', { name: /^새 비밀번호 확인/ }).fill('only-i-know-this')
  await page.getByRole('button', { name: '비밀번호 변경' }).click()
  await expect(page.getByLabel('프롬프트 입력')).toBeVisible()
})

test('coming back from Google without an account says why, once', async ({ page }, testInfo) => {
  await signedOutApp(page, testInfo)
  await page.goto('/projects?google=domain')
  await expect(page.getByRole('alert')).toContainText('이메일 도메인으로는 가입할 수 없습니다')
  await expect(page).toHaveURL(/\/projects$/)
  await expect(page.getByRole('link', { name: 'Google로 계속하기' })).toHaveAttribute('href', '/api/auth/google/start?next=%2Fprojects')
})
