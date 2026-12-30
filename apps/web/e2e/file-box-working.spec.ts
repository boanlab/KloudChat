import { expect, test, type Page, type TestInfo } from '@playwright/test'
import { chatId, composerFixture } from './composer-fixture'

/**
 * 파일함 「작업 문서」: one row per working document (HWP, Word, PowerPoint, web report, web slides),
 * newest edit first; filter, search, sort, paging, open in its editor, download, rename, delete.
 */

const id = (n: number) => `d${String(n).padStart(31, '0')}`
const base = Date.parse('2026-11-14T03:00:00.000Z')
const doc = (n: number, kind: string, title: string, extra: Record<string, unknown> = {}) => ({
  id: id(n), kind, title, version: 1, sessionId: null, sessionTitle: null, projectId: null,
  projectName: null, projectEmoji: null, createdAt: new Date(base - 86_400_000).toISOString(),
  updatedAt: new Date(base - n * 60_000).toISOString(), ...extra,
})

type Doc = ReturnType<typeof doc>

function documents(): Doc[] {
  return [
    doc(1, 'hwp', '직원 연수 공문', {
      version: 3, sessionId: chatId, sessionTitle: '지원 사업 공고 정리',
      projectId: 'p'.padEnd(32, '0'), projectName: '연수 준비', projectEmoji: '📚',
    }),
    doc(2, 'docx', '연수 결과 보고'),
    doc(3, 'pptx', '2027 사업 계획', { version: 5, sessionId: chatId, sessionTitle: '지원 사업 공고 정리' }),
    doc(4, 'report', '분기 성과 보고서', { version: 2 }),
    doc(5, 'deck', '사업 설명회 발표', { version: 4, sessionId: chatId, sessionTitle: '지원 사업 공고 정리' }),
    // enough web reports for a second page
    ...Array.from({ length: 52 }, (_, i) => doc(10 + i, 'report', `주간 회의록 ${String(i + 1).padStart(2, '0')}`)),
  ]
}

/** `/artifacts/working` and the document actions, answered as the server does. */
async function fixture(page: Page, info: TestInfo) {
  const shell = await composerFixture(page, info)
  const docs = documents()
  const asked: string[] = []
  const renamed: Record<string, unknown>[] = []
  const deleted: string[] = []
  await page.route('**/api/artifacts/**', async (route) => {
    const request = route.request()
    const url = new URL(request.url())
    const path = url.pathname.slice(4)
    const method = request.method()
    if (method === 'GET' && path === '/artifacts/working') {
      asked.push(url.search)
      const q = (url.searchParams.get('q') ?? '').toLowerCase()
      const kind = url.searchParams.get('kind')
      const sort = url.searchParams.get('sort') ?? 'updated'
      const down = (url.searchParams.get('dir') ?? 'desc') === 'desc'
      const limit = Number(url.searchParams.get('limit') ?? 25)
      const start = Number(url.searchParams.get('offset') ?? url.searchParams.get('cursor') ?? 0)
      const named = docs.filter((row) => !q || row.title.toLowerCase().includes(q))
      const all = named.filter((row) => !kind || row.kind === kind)
      const value = (row: Doc) =>
        sort === 'title' ? row.title : sort === 'kind' ? row.kind : sort === 'version' ? row.version : row.updatedAt
      all.sort((a, b) => {
        const [x, y] = [value(a), value(b)]
        const by = x < y ? -1 : x > y ? 1 : a.id.localeCompare(b.id)
        return down ? -by : by
      })
      const counts = Object.fromEntries(['hwp', 'docx', 'pptx', 'report', 'deck']
        .map((k) => [k, named.filter((row) => row.kind === k).length]))
      return route.fulfill({ json: {
        items: all.slice(start, start + limit), total: all.length,
        next: start + limit < all.length ? String(start + limit) : null, counts,
      } })
    }
    const one = path.match(/^\/artifacts\/([^/]+)$/)
    if (one?.[1] === 'counts') return route.fallback()
    if (one && method === 'PATCH') {
      const body = request.postDataJSON() as Record<string, unknown>
      renamed.push(body)
      const row = docs.find((d) => d.id === one[1])!
      row.title = String(body.title)
      return route.fulfill({ json: { ...row, data: null } })
    }
    if (one && method === 'DELETE') {
      deleted.push(one[1])
      docs.splice(docs.findIndex((d) => d.id === one[1]), 1)
      return route.fulfill({ status: 204, body: '' })
    }
    // the editor opening it reads the document; not this spec's concern
    if (one && method === 'GET') {
      asked.push(`GET ${path}`)
      return route.fulfill({ status: 404, json: { detail: 'not_found' } })
    }
    const attach = path.match(/^\/artifacts\/([^/]+)\/(hwp|docx|pptx)\/session$/)
    if (attach && method === 'POST') {
      asked.push(`POST ${path}`)
      const row = docs.find((d) => d.id === attach[1])!
      return route.fulfill({ json: { ...row, sessionId: (request.postDataJSON() as { sessionId: string }).sessionId, data: null } })
    }
    const file = path.match(/^\/artifacts\/([^/]+)\/(hwp|docx|pptx)$/)
    if (file && method === 'GET') {
      return route.fulfill({
        body: 'PK', contentType: 'application/octet-stream',
        headers: { 'Content-Disposition': `attachment; filename*=UTF-8''${encodeURIComponent('직원 연수 공문.hwpx')}` },
      })
    }
    if (path.endsWith('/export') && method === 'GET') {
      asked.push(`GET ${path}${url.search}`)
      return route.fulfill({ body: '# 분기 성과 보고서', contentType: 'text/markdown' })
    }
    return route.fallback()
  })
  return { ...shell, asked, renamed, deleted }
}

const rows = (page: Page) => page.getByTestId('working-doc-row')

test('작업 문서 lists each document once, newest edit first, and filters, sorts and pages them', async ({ page }, info) => {
  const { unexpected, asked } = await fixture(page, info)
  await page.goto('/files')
  await page.getByRole('tab', { name: /작업 문서/ }).click()
  await expect(page).toHaveURL(/\/files\?tab=working$/)
  await expect(rows(page)).toHaveCount(15)
  // the badge counts every document, not the page
  await expect(page.getByRole('tab', { name: /작업 문서\s*57/ })).toHaveAttribute('aria-selected', 'true')
  await expect(rows(page).first()).toContainText('직원 연수 공문')
  const first = rows(page).first()
  await expect(first).toContainText('한글 문서')
  await expect(first).toContainText('v3')
  await expect(first.getByRole('link', { name: '📚 연수 준비' })).toBeVisible()
  await expect(first.getByRole('link', { name: '지원 사업 공고 정리' })).toBeVisible()
  await expect(rows(page).filter({ hasText: '연수 결과 보고' })).toContainText('대화 없음')

  const pager = page.getByRole('navigation', { name: '작업 문서 페이지' })
  await expect(pager).toContainText('1–15 / 전체 57건')
  await pager.getByRole('button', { name: '4페이지' }).click()
  await expect(rows(page)).toHaveCount(12)
  await pager.getByRole('button', { name: '1페이지' }).click()
  await expect(rows(page)).toHaveCount(15)

  // one format, then a title search over it; the format chips keep their counts
  await page.getByRole('button', { name: /^웹 보고서/ }).click()
  await expect(rows(page)).toHaveCount(15)
  await expect(page.getByRole('button', { name: /^PowerPoint 문서\s*1/ })).toBeVisible()
  await page.getByLabel('파일 검색').fill('성과')
  await expect(rows(page)).toHaveCount(1)
  await expect(rows(page)).toContainText('분기 성과 보고서')
  await page.getByRole('button', { name: /^모든 형식/ }).click()
  await page.getByLabel('파일 검색').fill('없는 제목')
  await expect(page.getByText('일치하는 문서가 없습니다')).toBeVisible()
  await page.getByLabel('파일 검색').fill('')

  // the column headings sort the whole list on the server, and the address keeps it
  const heading = (name: string) => page.getByRole('columnheader', { name })
  await expect(heading('마지막 수정')).toHaveAttribute('aria-sort', 'descending')
  await heading('제목').getByRole('button').click()
  await expect(page).toHaveURL(/sort=title&dir=asc/)
  await expect(heading('제목')).toHaveAttribute('aria-sort', 'ascending')
  await expect(heading('마지막 수정')).toHaveAttribute('aria-sort', 'none')
  await expect(rows(page).first()).toContainText('2027 사업 계획')
  expect(asked).toContain('?sort=title&dir=asc&limit=15')
  // the same heading again turns it round; the keyboard works it too
  await heading('제목').getByRole('button').focus()
  await page.keyboard.press('Enter')
  await expect(heading('제목')).toHaveAttribute('aria-sort', 'descending')
  await expect(rows(page).first()).toContainText('직원 연수 공문')
  await heading('버전 수').getByRole('button').click()
  await expect(page).toHaveURL(/sort=version&dir=desc/)
  await expect(rows(page).first()).toContainText('2027 사업 계획')
  await page.reload()
  await expect(heading('버전 수')).toHaveAttribute('aria-sort', 'descending')
  await expect(rows(page).first()).toContainText('2027 사업 계획')
  await expect(page.getByTestId('phone-sort')).toBeHidden()
  expect(unexpected).toEqual([])
})

test('작업 문서 opens each kind in its editor, downloads it, renames and deletes it', async ({ page }, info) => {
  const { unexpected, asked, renamed, deleted } = await fixture(page, info)
  await page.goto('/files?tab=working')
  await expect(rows(page)).toHaveCount(15)

  // its own format: the office file as kept, a web report as Markdown
  const saving = page.waitForEvent('download')
  await page.getByRole('button', { name: '직원 연수 공문 내려받기' }).click()
  expect((await saving).suggestedFilename()).toBe('직원 연수 공문.hwpx')
  const markdown = page.waitForEvent('download')
  await page.getByRole('button', { name: '분기 성과 보고서 내려받기' }).click()
  expect((await markdown).suggestedFilename()).toBe('분기 성과 보고서.md')
  expect(asked).toContain(`GET /artifacts/${id(4)}/export?format=md`)

  await page.getByRole('button', { name: '연수 결과 보고 이름 바꾸기' }).click()
  const dialog = page.getByRole('dialog', { name: '이름 바꾸기' })
  await dialog.getByLabel('문서 이름').fill('연수 결과 보고 (최종)')
  await dialog.getByRole('button', { name: '저장' }).click()
  await expect(dialog).toHaveCount(0)
  await expect(rows(page).filter({ hasText: '연수 결과 보고 (최종)' })).toHaveCount(1)
  expect(renamed).toEqual([{ title: '연수 결과 보고 (최종)' }])

  await page.getByRole('button', { name: '사업 설명회 발표 삭제' }).click()
  const confirm = page.getByRole('dialog', { name: '사업 설명회 발표 삭제' })
  await expect(confirm).toContainText('버전 기록도 함께 삭제됩니다')
  await confirm.getByRole('button', { name: '삭제', exact: true }).click()
  await expect(rows(page).filter({ hasText: '사업 설명회 발표' })).toHaveCount(0)
  await expect(page.getByRole('tab', { name: /작업 문서\s*56/ })).toBeVisible()
  expect(deleted).toEqual([id(5)])

  // in its conversation, beside it
  await page.getByRole('button', { name: '2027 사업 계획 편집기에서 열기' }).click()
  await expect(page).toHaveURL(new RegExp(`/s/${chatId}`))
  await expect.poll(() => asked).toContain(`GET /artifacts/${id(3)}`)

  // an office file with no conversation joins a new chat
  await page.goto('/files?tab=working')
  await page.getByRole('button', { name: '연수 결과 보고 (최종)', exact: true }).click()
  await expect(page).toHaveURL(/\/s\/(?!c0000000000000000000000000000001)[^/?]+/)
  expect(asked.some((line) => line.startsWith(`POST /artifacts/${id(2)}/docx/session`))).toBe(true)

  // a web report with none opens in its panel over the file box
  await page.goto('/files?tab=working')
  await page.getByRole('button', { name: '분기 성과 보고서 편집기에서 열기' }).click()
  await expect(page).toHaveURL(new RegExp(`/files\\?tab=working&doc=${id(4)}`))
  await expect.poll(() => asked).toContain(`GET /artifacts/${id(4)}`)
  expect(unexpected).toEqual([])
})

test('on a phone 작업 문서 keeps each title whole and its controls behind ⋯ @phone', async ({ page }, info) => {
  test.skip((page.viewportSize()?.width ?? 0) > 640, 'phone width')
  const { unexpected } = await fixture(page, info)
  await page.goto('/files?tab=working')
  await expect(rows(page)).toHaveCount(10)
  const row = rows(page).first()
  const title = row.getByRole('button', { name: '직원 연수 공문', exact: true })
  await expect(title).toBeVisible()
  const width = page.viewportSize()!.width
  // One row each: every control is in the sheet.
  await row.getByRole('button', { name: '직원 연수 공문 더보기' }).click()
  const sheet = page.getByRole('menu', { name: '직원 연수 공문 더보기' })
  for (const control of ['편집기에서 열기', '내려받기', '이름 바꾸기', '삭제']) {
    const box = await sheet.getByRole('button', { name: `직원 연수 공문 ${control}` }).boundingBox()
    expect(box!.width).toBeGreaterThan(width * 0.8)
  }
  await page.keyboard.press('Escape')
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width)
  // no heading row on a phone: the column and the direction instead
  await expect(page.getByRole('columnheader', { name: '제목' })).toBeHidden()
  await page.getByLabel('정렬 기준').selectOption('title')
  await expect(page).toHaveURL(/sort=title&dir=asc/)
  await expect(rows(page).first()).toContainText('2027 사업 계획')
  await page.getByRole('button', { name: '오름차순 정렬됨, 내림차순으로 변경' }).click()
  await expect(page).toHaveURL(/sort=title&dir=desc/)
  await expect(rows(page).first()).toContainText('직원 연수 공문')
  expect(unexpected).toEqual([])
})

test('on a phone the file box tabs show the ones off screen and bring 작업 문서 into view @phone', async ({ page }, info) => {
  test.skip((page.viewportSize()?.width ?? 0) > 640, 'phone width')
  const { unexpected } = await fixture(page, info)
  for (const width of [390, 360]) {
    await page.setViewportSize({ width, height: 844 })
    await page.goto('/files')
    const tab = page.getByRole('tab', { name: /^작업 문서/ })
    await expect(tab).toBeAttached()
    const inside = async () => {
      const box = await tab.boundingBox()
      return box !== null && box.x >= 0 && box.x + box.width <= width
    }
    if (!(await inside())) {
      // cut off: the row says so with an arrow, which brings it into view
      const more = page.getByTestId('tabs-more-right')
      await expect(more).toBeVisible()
      await more.click()
      await expect.poll(inside).toBe(true)
    }
    await tab.click()
    await expect(tab).toHaveAttribute('aria-selected', 'true')
    await expect.poll(inside).toBe(true)
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width)
    // opened straight on the tab: already in view
    await page.goto('/files?tab=working')
    await expect(tab).toHaveAttribute('aria-selected', 'true')
    await expect.poll(inside).toBe(true)
  }
  expect(unexpected).toEqual([])
})
