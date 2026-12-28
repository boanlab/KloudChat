import { expect, test, type Page } from '@playwright/test'
import { readFile } from 'node:fs/promises'
import {
  approveOnce, deckEditor, deckHeader, deckNotes, deckPanel, deckReview, deckStage, deckThumbs,
  deckTitle, deckToolbar, deckToolbarMenu, deckType, saveDeck, signIn, ribbonTab,
} from './helpers'

/** The report and deck panels as working surfaces, on artifacts posted straight to the API. */

const AS_USER = `async (path, init) => {
  const login = await fetch('/api/auth/login', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ email: 'e2e-personas@example.com', password: 'personas-playwright-pass' }),
  })
  const { accessToken } = await login.json()
  const r = await fetch(path, {
    ...(init || {}),
    headers: { ...((init || {}).headers || {}), Authorization: 'Bearer ' + accessToken },
  })
  if (!r.ok || r.status === 204) return null
  return await r.json()
}`

function post(page: Page, payload: unknown) {
  return page.evaluate(
    async ([fn, body]) =>
      await eval(fn as string)('/api/artifacts', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
      }),
    [AS_USER, payload] as const,
  )
}

function remove(page: Page, id: string) {
  return page.evaluate(
    async ([fn, artifactId]) =>
      await eval(fn as string)(`/api/artifacts/${artifactId}`, { method: 'DELETE' }),
    [AS_USER, id] as const,
  )
}

/** Opens an artifact by title and returns its dialog. Reports and decks are listed in
 *  파일함 › 작업 문서 (the doc param opens the same modal); HTML pages are on the 아티팩트 page. */
async function openPreview(page: Page, title: string) {
  const found = (await page.evaluate(
    async ([fn, q]) => await eval(fn as string)(`/api/artifacts/working?q=${encodeURIComponent(q)}`),
    [AS_USER, title] as const,
  )) as { items?: { id: string; title: string }[] } | null
  const doc = found?.items?.find((row) => row.title === title)
  if (doc) {
    await page.goto(`/files?tab=working&doc=${doc.id}`)
  } else {
    await page.goto('/artifacts')
    await page.getByRole('button', { name: `${title} 열기` }).first().click()
  }
  const dialog = page.getByRole('dialog')
  await expect(dialog).toBeVisible({ timeout: 15_000 })
  return dialog
}

const SLIDES = [
  { id: 's1', layout: 'title', title: '가상환경 관리', body: '연구실 신입생 대상', accent: '#5b5bd6' },
  { id: 's2', layout: 'bullets', title: '왜 격리하는가', bullets: ['의존성 충돌', '재현 가능성'], notes: '여기서 사례를 든다' },
  { id: 's3', layout: 'bullets', title: 'venv 로 시작하기', bullets: ['python -m venv .venv', 'source .venv/bin/activate'] },
  { id: 's4', layout: 'quote', title: '요약', body: '환경은 코드의 일부다' },
]

test.describe('슬라이드 패널', () => {
  let deckId = ''
  const title = `패널 확인 덱 ${Date.now().toString(36)}`

  test.beforeAll(async ({ browser }) => {
    const page = await browser.newPage()
    await signIn(page)
    const deck = await post(page, {
      kind: 'deck',
      title,
      data: { kind: 'deck', theme: '기본', slides: SLIDES },
    })
    deckId = (deck as { id: string }).id
    await page.close()
  })

  test.afterAll(async ({ browser }) => {
    if (!deckId) return
    const page = await browser.newPage()
    await signIn(page)
    await remove(page, deckId)
    await page.close()
  })

  /** Waits for the PATCH 저장 sends. */
  const patched = (page: Page) => page.waitForResponse((response) =>
    response.url().includes(`/api/artifacts/${deckId}`) && response.request().method() === 'PATCH',
  )

  test('레일이 모든 장을 담고, 고른 장이 무대에 선다', async ({ page }) => {
    await signIn(page)
    const panel = await openPreview(page, title)
    for (const heading of await panel.locator(`[title="${title}"]`).all()) {
      expect((await heading.boundingBox())?.height).toBeLessThanOrEqual(24)
      await expect(heading).toHaveCSS('white-space', 'nowrap')
    }
    // Rail and stage share one renderer: title size / width is the same ratio on both.
    const thumb = deckThumbs(page).first().locator('.kc-tframe')
    const stage = deckStage(page).locator('div.aspect-video').first()
    await expect(stage).toContainText(SLIDES[0].title)
    const [thumbMetric, stageMetric] = await Promise.all([
      thumb.evaluate((node) => ({ width: node.getBoundingClientRect().width, font: Number.parseFloat(getComputedStyle(node.querySelector('h3')!).fontSize) })),
      stage.evaluate((node) => ({ width: node.getBoundingClientRect().width, font: Number.parseFloat(getComputedStyle(node.querySelector('h3')!).fontSize) })),
    ])
    expect(Math.abs(thumbMetric.font / thumbMetric.width - stageMetric.font / stageMetric.width)).toBeLessThan(0.015)
    // One numbered thumbnail per slide.
    await expect(deckThumbs(page)).toHaveCount(SLIDES.length)
    await expect(deckThumbs(page).locator('.kc-num')).toHaveText(SLIDES.map((_, i) => String(i + 1)))

    // The stage follows the rail.
    await deckEditor(page).getByRole('button', { name: '3번 장' }).click()
    await expect(deckThumbs(page).nth(2)).toHaveAttribute('aria-current', 'true')
    await expect(deckStage(page).getByText('python -m venv .venv').first()).toBeVisible()
    // End in the rail goes to the last slide.
    await deckEditor(page).locator('.kc-rail-list').focus()
    await page.keyboard.press('End')
    await expect(deckThumbs(page).nth(SLIDES.length - 1)).toHaveAttribute('aria-current', 'true')
    await expect(deckStage(page).getByText('환경은 코드의 일부다').first()).toBeVisible()
  })

  test('앞뒤 화살표로 장을 넘긴다', async ({ page }) => {
    await signIn(page)
    await openPreview(page, title)
    // A press on the slide's surround, then the arrows step the slides; the notes follow.
    await deckThumbs(page).first().click()
    await deckStage(page).click({ position: { x: 4, y: 4 } })
    await page.keyboard.press('ArrowRight')
    await expect(deckThumbs(page).nth(1)).toHaveAttribute('aria-current', 'true')
    await expect(deckStage(page).getByText('의존성 충돌').first()).toBeVisible()
    await expect(deckNotes(page)).toHaveValue('여기서 사례를 든다')
    await page.keyboard.press('ArrowLeft')
    await expect(deckThumbs(page).first()).toHaveAttribute('aria-current', 'true')
    await expect(deckStage(page).getByText('연구실 신입생 대상').first()).toBeVisible()
  })

  test('320px 폭에서는 읽기만 하고, 머리말 버튼이 눌린다', async ({ page }) => {
    await page.setViewportSize({ width: 320, height: 720 })
    await signIn(page)
    const panel = await openPreview(page, title)

    // A phone reads only: no toolbar, no 저장; 발표 sits in the header.
    await expect(panel.getByTestId('office-read-only')).toBeVisible()
    await expect(deckToolbar(page)).toHaveCount(0)
    await expect(deckHeader(page).getByRole('button', { name: '저장', exact: true })).toHaveCount(0)
    await expect(deckEditor(page).locator('[contenteditable="true"]')).toHaveCount(0)
    await expect(deckNotes(page)).toHaveAttribute('readonly', '')

    // One header row of icons, each a full touch target inside the screen.
    const head = deckHeader(page)
    for (const name of ['발표', '내려받기', '더보기', '닫기']) {
      const button = head.getByRole('button', { name, exact: true }).first()
      await expect(button).toBeVisible()
      const box = await button.boundingBox()
      expect(box?.height).toBeGreaterThanOrEqual(31.5)
      expect(box?.width).toBeGreaterThanOrEqual(31.5)
      expect((box?.x ?? 0) + (box?.width ?? 0)).toBeLessThanOrEqual(320)
    }
    // Sharing folds into 더보기 at this width; the menu stays on screen.
    await head.getByRole('button', { name: '더보기' }).click()
    await expect(page.getByRole('menuitem', { name: '이 아티팩트만 공유' })).toBeVisible()
    const moreMenu = page.locator('[role="menu"]:visible').first()
    const moreBox = await moreMenu.boundingBox()
    expect(moreBox?.x).toBeGreaterThanOrEqual(0)
    expect((moreBox?.x ?? 0) + (moreBox?.width ?? 0)).toBeLessThanOrEqual(320)
    await page.keyboard.press('Escape')

    // The slides still step in the rail, which runs under the slide.
    await deckEditor(page).getByRole('button', { name: '2번 장' }).click()
    await expect(deckNotes(page)).toHaveValue('여기서 사례를 든다')
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(320)
  })

  test('발표 모드는 노트를 달고 키보드로 넘어간다', async ({ page }) => {
    await signIn(page)
    await openPreview(page, title)
    await deckToolbar(page).getByRole('button', { name: '발표', exact: true }).click()

    const stage = page.getByRole('dialog', { name: '발표 모드' })
    await expect(stage).toBeVisible()
    await expect(stage.getByText(`1 / ${SLIDES.length}`)).toBeVisible()
    await expect(stage.getByRole('button', { name: '발표 시간 초기화' })).toHaveText(/^00:0\d$/)
    await expect(stage.getByRole('button', { name: '전체 화면' })).toHaveAttribute('aria-pressed', 'false')

    await page.keyboard.press('ArrowRight')
    await expect(stage.getByText(`2 / ${SLIDES.length}`)).toBeVisible()
    await expect(stage.getByText('여기서 사례를 든다')).toBeVisible()

    await stage.getByRole('button', { name: '발표 시간 초기화' }).click()
    await expect(stage.getByRole('button', { name: '발표 시간 초기화' })).toHaveText('00:00')

    await page.keyboard.press('Escape')
    await expect(stage).toBeHidden()
    await expect(deckToolbar(page).getByRole('button', { name: '발표', exact: true })).toBeVisible()
  })

  test('장별 검토 메모를 저장하고 해결 상태로 관리한다', async ({ page }) => {
    await signIn(page)
    let panel = await openPreview(page, title)
    const review = await deckReview(page)
    await expect(review.getByText('1번 장에 메모 추가')).toBeVisible()

    // Review notes are notes on the deck, not edits of it: saved at once.
    await review.getByLabel('메모 내용').fill('표지의 대상 독자를 더 크게 보여 주세요.')
    const saved = patched(page)
    await review.getByRole('button', { name: '메모 추가' }).click()
    await saved
    await expect(review.getByText('표지의 대상 독자를 더 크게 보여 주세요.')).toBeVisible()
    await expect(panel.getByLabel('미해결 메모 1개')).toBeVisible()

    await review.getByRole('button', { name: '검토 메모 닫기' }).click()
    await deckHeader(page).getByRole('button', { name: '내려받기', exact: true }).click()
    await expect(page.getByText(/내보내기 전 확인 \d+건/)).toBeVisible()
    await page.getByRole('menuitem', { name: '미해결 검토 메모 1개' }).click()
    await expect(review).toBeVisible()

    // Notes are artifact data.
    await page.reload()
    panel = await openPreview(page, title)
    const restored = await deckReview(page)
    await expect(restored.getByText('표지의 대상 독자를 더 크게 보여 주세요.')).toBeVisible()

    const resolved = patched(page)
    await restored.getByRole('button', { name: '해결됨으로 표시' }).click()
    await resolved
    await expect(restored.getByRole('button', { name: '다시 열기' })).toBeVisible()

    // A later slide edit, saved with 저장, must not erase review metadata.
    await restored.getByRole('button', { name: '검토 메모 닫기' }).click()
    await deckThumbs(page).first().click()
    await deckType(deckTitle(page), '가상환경 관리 (검토 뒤)')
    await saveDeck(page)
    await expect(panel.getByText('그사이 다른 버전이 저장되어 편집 내용을 저장하지 않았습니다.')).toHaveCount(0)

    await page.reload()
    panel = await openPreview(page, title)
    const again = await deckReview(page)
    await expect(again.getByText('표지의 대상 독자를 더 크게 보여 주세요.')).toBeVisible()
    await expect(again.getByRole('button', { name: '다시 열기' })).toBeVisible()

    const deleted = patched(page)
    await again.getByRole('button', { name: '메모 삭제' }).click()
    await deleted
    await expect(panel.getByText('표지의 대상 독자를 더 크게 보여 주세요.')).toHaveCount(0)
  })

  test('팩트체크·다시 만들기·내보내기는 머리말에서 바로 찾는다', async ({ page }) => {
    await signIn(page)
    await openPreview(page, title)
    await expect(deckToolbar(page)).toBeVisible()
    await expect(deckHeader(page).getByRole('button', { name: '내려받기', exact: true })).toBeEnabled()
    await deckHeader(page).getByRole('button', { name: '더보기' }).click()
    for (const name of ['검토', '발표', '이 장 다시 만들기', '이 장 팩트체크', '버전 기록']) {
      await expect(page.getByRole('menuitem', { name, exact: true })).toBeVisible()
    }
    await page.keyboard.press('Escape')
  })

  test('내려받기 메뉴에서 PPTX와 PDF를 실제로 내려받는다', async ({ page }) => {
    await signIn(page)
    await openPreview(page, title)
    for (const [label, extension, magic] of [
      ['PowerPoint', 'pptx', 'PK'],
      ['PDF (발표용)', 'pdf', '%PDF'],
    ] as const) {
      await deckHeader(page).getByRole('button', { name: '내려받기', exact: true }).click()
      const download = page.waitForEvent('download', { timeout: 90_000 })
      await page.getByRole('menuitem', { name: label }).click()
      const file = await download
      expect(file.suggestedFilename()).toMatch(new RegExp(`\\.${extension}$`, 'i'))
      const path = await file.path()
      expect(path).toBeTruthy()
      const bytes = await readFile(path!)
      expect(bytes.subarray(0, magic.length).toString()).toBe(magic)
      expect(bytes.length).toBeGreaterThan(2_000)
    }
  })

  test('편집 토글 없이 도구 줄은 하나다', async ({ page }) => {
    await signIn(page)
    const panel = await openPreview(page, title)
    // Always editable on a desktop, as the PowerPoint editor is: no 편집, no tabs.
    await expect(deckHeader(page).getByRole('button', { name: '편집', exact: true })).toHaveCount(0)
    await expect(panel.getByRole('tab')).toHaveCount(0)
    await expect(panel.getByLabel('즐겨찾기')).toHaveCount(0)
    await expect(deckToolbar(page)).toHaveCount(1)
    await expect(deckStage(page).locator('[contenteditable="true"]').first()).toBeVisible()
  })

  test('슬라이드 변경을 저장하지 않고 닫으려면 먼저 확인한다', async ({ page }) => {
    await signIn(page)
    const panel = await openPreview(page, title)
    await deckThumbs(page).first().click()
    await deckType(deckTitle(page), '아직 저장하지 않은 슬라이드 제목')
    await deckNotes(page).fill('아직 저장하지 않은 발표자 노트')
    await deckNotes(page).blur()
    await expect(deckHeader(page).getByText('저장 안 됨')).toBeVisible()
    await deckHeader(page).getByRole('button', { name: '닫기' }).click()
    const confirm = page.getByRole('dialog', { name: /저장하지 않은 (편집|변경 내용)이 있습니다/ })
    await expect(confirm).toBeVisible()
    await confirm.getByRole('button', { name: '취소' }).click()
    await expect(panel).toBeVisible()
    await expect(deckNotes(page)).toHaveValue('아직 저장하지 않은 발표자 노트')
    await deckHeader(page).getByRole('button', { name: '닫기' }).click()
    await confirm.getByRole('button', { name: /^(버리기|저장하지 않고 닫기)$/ }).click()
    await expect(deckPanel(page)).toHaveCount(0)
  })

  test('슬라이드 편집 중 다른 저장을 덮어쓰지 않고 최신본으로 복구한다', async ({ page }) => {
    await signIn(page)
    const panel = await openPreview(page, title)
    await deckThumbs(page).first().click()
    await deckType(deckTitle(page), '로컬 제목')

    await page.evaluate(async ([fn, id]) => {
      const artifact = await eval(fn as string)(`/api/artifacts/${id}`)
      const data = artifact.data
      data.slides[0].body = '외부 편집 보존'
      await eval(fn as string)(`/api/artifacts/${id}`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ data, expectedVersion: artifact.version }),
      })
    }, [AS_USER, deckId] as const)

    // 저장 is conditional on the version the edits started from: it does not overwrite.
    await deckHeader(page).getByRole('button', { name: '저장', exact: true }).click()
    const notice = panel.getByRole('status').filter({ hasText: '그사이 다른 버전이 저장되어 편집 내용을 저장하지 않았습니다.' })
    await expect(notice).toBeVisible()
    await expect(deckTitle(page)).toHaveText('로컬 제목')
    await expect(deckHeader(page).getByText('저장 안 됨')).toBeVisible()
    await expect(notice.getByRole('button', { name: '내 편집 내려받기' })).toBeVisible()

    const stored = await page.evaluate(async ([fn, id]) => await eval(fn as string)(`/api/artifacts/${id}`), [AS_USER, deckId] as const)
    expect((stored as { data: { slides: Array<{ body?: string }> } }).data.slides[0].body).toBe('외부 편집 보존')

    await notice.getByRole('button', { name: '최신 버전 불러오기' }).click()
    await expect(notice).toHaveCount(0)
    await expect(deckStage(page).getByText('외부 편집 보존').first()).toBeVisible()
    await expect(deckTitle(page)).not.toHaveText('로컬 제목')
  })

  test('Ctrl+S로 슬라이드 편집을 저장한다', async ({ page }) => {
    await signIn(page)
    await openPreview(page, title)
    await deckThumbs(page).nth(2).click()
    const box = deckTitle(page)
    await box.click()
    await box.fill('Ctrl+S로 저장한 슬라이드')
    expect(await page.evaluate(() => window.dispatchEvent(new Event('beforeunload', { cancelable: true })))).toBe(false)
    const saved = patched(page)
    // Ctrl+S from inside the box commits it and saves, as the PowerPoint editor does.
    await box.press('Control+s')
    await saved
    await expect(deckHeader(page).getByText('저장 안 됨')).toHaveCount(0)
    expect(await page.evaluate(() => window.dispatchEvent(new Event('beforeunload', { cancelable: true })))).toBe(true)
    await expect(deckStage(page).getByText('Ctrl+S로 저장한 슬라이드').first()).toBeVisible()
  })

  test('이전 슬라이드를 확인 후 복원하고 바로 다시 편집한다', async ({ page }) => {
    await signIn(page)
    const before = await page.evaluate(async ([fn, id]) => await eval(fn as string)(`/api/artifacts/${id}`), [AS_USER, deckId] as const) as { version: number; data: { slides: Array<Record<string, unknown> & { title: string; body?: string }> } }
    const changed = structuredClone(before.data)
    changed.slides[0].body = '복원하면 사라질 슬라이드 문장'
    ;[changed.slides[0], changed.slides[1]] = [changed.slides[1], changed.slides[0]]
    await page.evaluate(async ([fn, id, data, version]) => await eval(fn as string)(`/api/artifacts/${id}`, {
      method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ data, expectedVersion: version }),
    }), [AS_USER, deckId, changed, before.version] as const)

    const panel = await openPreview(page, title)
    await deckThumbs(page).first().click()
    await deckType(deckTitle(page), '저장하지 않은 슬라이드 편집')
    // 버전 기록 from the header's 더보기, as on every document panel.
    await deckHeader(page).getByRole('button', { name: '더보기' }).click()
    await page.getByRole('menuitem', { name: '버전 기록' }).click()
    const history = page.getByRole('dialog', { name: '버전 기록' })
    await history.getByRole('button', { name: `v${before.version} 내용 보기` }).click()
    await expect(history.getByLabel(`v${before.version} 내용 미리보기`)).toContainText(before.data.slides[0].body ?? before.data.slides[0].title)
    await expect(history.getByLabel('현재 버전과 변경 내용 비교')).toContainText('수정 1장')
    await expect(history.getByLabel('현재 버전과 변경 내용 비교')).toContainText('이동 2장')
    await history.getByRole('button', { name: `v${before.version} 복원` }).click()
    const confirm = page.getByRole('dialog', { name: `v${before.version} 버전을 복원할까요?` })
    await expect(confirm).toContainText('저장하지 않은 변경 내용은 사라집니다')
    await confirm.getByRole('button', { name: '이 버전 복원' }).click()
    await expect(deckHeader(page).getByText('저장 안 됨')).toHaveCount(0)
    await expect(panel.getByText('저장하지 않은 슬라이드 편집')).toHaveCount(0)
    await expect(panel.getByText('복원하면 사라질 슬라이드 문장')).toHaveCount(0)

    // Editing straight after the restore saves on the restored version.
    await deckThumbs(page).first().click()
    await deckType(deckTitle(page), '복원 뒤 재저장')
    await saveDeck(page)
    await expect(panel.getByText('그사이 다른 버전이 저장되어 편집 내용을 저장하지 않았습니다.')).toHaveCount(0)
  })

  test('같은 덱을 세 가지 디자인 계열로 바꾸고 저장한다', async ({ page }) => {
    await signIn(page)
    const panel = await openPreview(page, title)

    const captures: Buffer[] = []
    for (const [look, storedStyle] of [
      ['포스터형', 'poster'],
      ['미니멀', 'minimal'],
      ['편집형', 'editorial'],
    ] as const) {
      // 테마 › a look; like every edit it is saved with 저장
      const menu = await deckToolbarMenu(page, '테마')
      await menu.getByRole('menuitemradio', { name: look, exact: true }).click()
      const saved = patched(page)
      await saveDeck(page)
      await saved
      const again = await deckToolbarMenu(page, '테마')
      await expect(again.getByRole('menuitemradio', { name: look, exact: true })).toHaveAttribute('aria-checked', 'true')
      await page.keyboard.press('Escape')
      const artifact = await page.evaluate(
        async ([fn, id]) => await eval(fn as string)(`/api/artifacts/${id}`),
        [AS_USER, deckId] as const,
      )
      expect((artifact as { data: { design: { visualStyle: string } } }).data.design.visualStyle).toBe(storedStyle)
      captures.push(await panel.screenshot())
    }
    expect(captures[0].equals(captures[1])).toBe(false)
    expect(captures[1].equals(captures[2])).toBe(false)

    // 테마 › 강조색
    const menu = await deckToolbarMenu(page, '테마')
    await menu.getByRole('group', { name: '강조색 선택' }).getByRole('button', { name: '청록', exact: true }).click()
    const recoloured = patched(page)
    await saveDeck(page)
    await recoloured
    const recolouredDeck = await page.evaluate(async ([fn, id]) => await eval(fn as string)(`/api/artifacts/${id}`), [AS_USER, deckId] as const)
    expect((recolouredDeck as { data: { design: { accent: string; visualStyle: string } } }).data.design).toMatchObject({ accent: '#0f766e', visualStyle: 'editorial' })
  })
})

/** A 서식 deck: one HTML document with one `<section class="slide">` per slide, as
 *  `design_templates.assemble` writes it. */
const PAGE_DECK = `<!doctype html>
<html lang="ko">
<head>
<meta charset="utf-8" />
<title>학과 서버 교체</title>
<style>
  body { margin: 0; scroll-snap-type: y mandatory; font-family: sans-serif; }
  .slide { scroll-snap-align: start; min-height: 100vh; padding: 7vh 8vw; border-left: 6px solid #5b5bd6; }
  .slide h2 { font-size: 2.4rem; letter-spacing: -0.02em; }
</style>
</head>
<body>
<section class="slide cover"><h2>학과 서버 교체</h2><p class="lead">2026년 상반기 계획</p><span class="num">1</span></section>
<section class="slide"><h2>지금의 문제</h2><ul><li>디스크가 매주 찬다</li><li>야간 배치가 밀린다</li></ul><span class="num">2</span></section>
<section class="slide quote"><h2>제안</h2><blockquote>고칠 것은 장비가 아니라 주기다</blockquote><span class="num">3</span></section>
</body>
</html>`

const PAGE_DOC = `<!doctype html>
<html lang="ko">
<head><meta charset="utf-8" /><title>한 장 요약</title></head>
<body>
<div class="cover"><h1>한 장 요약</h1></div>
<section><h2>결정할 것</h2><p>교체 주기를 3년으로 줄일지.</p></section>
</body>
</html>`

test.describe('서식으로 만든 덱', () => {
  let deckId = ''
  let docId = ''
  const title = `패널 확인 서식 덱 ${Date.now().toString(36)}`
  const docTitle = `패널 확인 서식 문서 ${Date.now().toString(36)}`

  test.beforeAll(async ({ browser }) => {
    const page = await browser.newPage()
    await signIn(page)
    const deck = await post(page, {
      kind: 'html',
      title,
      data: { kind: 'html', content: PAGE_DECK, templateId: 'deck-editorial', blocks: [] },
    })
    deckId = (deck as { id: string }).id
    const doc = await post(page, {
      kind: 'html',
      title: docTitle,
      data: { kind: 'html', content: PAGE_DOC, templateId: 'doc-comparison', blocks: [] },
    })
    docId = (doc as { id: string }).id
    await page.close()
  })

  test.afterAll(async ({ browser }) => {
    const page = await browser.newPage()
    await signIn(page)
    if (deckId) await remove(page, deckId)
    if (docId) await remove(page, docId)
    await page.close()
  })

  test('덱은 서식으로 만들었어도 발표할 수 있다', async ({ page }) => {
    await signIn(page)
    const panel = await openPreview(page, title)
    await expect(panel.getByRole('button', { name: '미리보기' })).toBeVisible()

    await panel.getByRole('button', { name: '발표' }).click()
    const stage = page.getByRole('dialog', { name: '발표 모드' })
    await expect(stage).toBeVisible()
    await expect(stage.getByText('1 / 3')).toBeVisible()

    // Each shown page carries the seed's stylesheet and only that slide. Read via
    // `srcdoc`: the frame is sandboxed to `allow-scripts` with no `allow-same-origin`.
    const shown = async () => (await stage.locator('iframe').getAttribute('srcdoc')) ?? ''
    let doc = await shown()
    expect(doc).toContain('scroll-snap-align')
    expect(doc).toContain('2026년 상반기 계획')
    expect((doc.match(/<section/g) ?? []).length).toBe(1)

    await page.keyboard.press('ArrowRight')
    await expect(stage.getByText('2 / 3')).toBeVisible()
    doc = await shown()
    expect(doc).toContain('야간 배치가 밀린다')
    expect(doc).not.toContain('고칠 것은 장비가 아니라 주기다')

    await page.keyboard.press('Escape')
    await expect(stage).toBeHidden()
    await expect(panel.getByRole('button', { name: '발표' })).toBeVisible()
  })

  test('장 목록으로 원하는 장에 바로 간다', async ({ page }) => {
    await signIn(page)
    const panel = await openPreview(page, title)
    await panel.getByRole('button', { name: '발표' }).click()
    const stage = page.getByRole('dialog', { name: '발표 모드' })

    await stage.getByRole('button', { name: '장 목록' }).click()
    const list = stage.getByRole('navigation', { name: '장 목록' })
    await expect(list.getByText('지금의 문제')).toBeVisible()
    await list.getByRole('button', { name: '3번 장' }).click()
    await expect(stage.getByText('3 / 3')).toBeVisible()
    expect(await stage.locator('iframe').getAttribute('srcdoc')).toContain(
      '고칠 것은 장비가 아니라 주기다',
    )
  })

  test('문서 서식에는 발표 버튼이 없다', async ({ page }) => {
    await signIn(page)
    const panel = await openPreview(page, docTitle)
    // The listing carries no markup; wait for the document itself.
    await expect(panel.locator('iframe')).toHaveAttribute('srcdoc', /한 장 요약/, {
      timeout: 15_000,
    })
    await expect(panel.getByRole('button', { name: '내려받기', exact: true })).toBeVisible()
    await expect(panel.getByRole('button', { name: '발표' })).toHaveCount(0)
  })
})

/** The work log card during a run and after it settles. Needs a real generation: steps are not stored. */
test('작업 단계 카드는 남은 개수를 세다 접힌다', async ({ page }) => {
  test.setTimeout(420_000)
  await signIn(page)

  await page.goto('/new/slides')
  await page.getByLabel('프롬프트 입력').fill('파이썬 가상환경을 설명하는 짧은 발표 슬라이드')
  await page.getByLabel('프롬프트 입력').press('Enter')
  await expect(page).toHaveURL(/\/s\/[0-9a-f]{32}/, { timeout: 60_000 })

  // Approve the plan and leave the run going.
  await approveOnce(page, 360_000)

  // Open while it runs, each step counting against the outline's total.
  const running = page.getByRole('button', { name: /만드는 중…/ })
  await expect(running).toBeVisible({ timeout: 180_000 })
  await expect(running).toHaveAttribute('aria-expanded', 'true')
  await expect(page.getByText(/\(\d+\/\d+\)/).first()).toBeVisible({ timeout: 180_000 })

  await expect(page.locator('.line-through').first()).toBeVisible({ timeout: 180_000 })

  await expect(page.getByLabel('중지')).toHaveCount(0, { timeout: 360_000 })

  // Below 1024px the finished deck's panel covers the conversation.
  const closePanel = page.locator('[data-panel="artifact"]').getByRole('button', { name: '닫기' })
  if (await closePanel.first().isVisible().catch(() => false)) await closePanel.first().click()

  const done = page.getByRole('button', { name: /만들었습니다|작성했습니다|완성하지 못했습니다/ }).first()
  await expect(done).toBeVisible()
  await expect(done).toHaveAttribute('aria-expanded', 'false')
  await done.click()
  await expect(done).toHaveAttribute('aria-expanded', 'true')
  await expect(page.locator('.line-through').first()).toBeVisible()
})

/** Closing and reopening the artifact panel from its conversation. */
test('아티팩트는 대화에서 열고, 닫고, 다시 열 수 있다', async ({ page }) => {
  test.setTimeout(120_000)
  await signIn(page)

  const session = await page.evaluate(async (fn) => {
    const rows = await eval(fn)('/api/sessions')
    const list = Array.isArray(rows) ? rows : (rows?.items ?? [])
    return list.find((s: { artifactId: string | null }) => s.artifactId) ?? null
  }, AS_USER)
  test.skip(!session, '아티팩트가 붙은 대화가 아직 없습니다.')

  await page.goto(`/s/${session.id}`)
  // The panel arrives open. `aside` is also the sidebar; the artifact panel has the close button.
  const open = page.getByRole('button', { name: /열기$/ })
  const panel = page
    .locator('aside')
    .filter({ has: page.getByRole('button', { name: '닫기' }) })
  await expect(panel).toBeVisible({ timeout: 20_000 })

  // Three widths, one button named for what pressing it does.
  const only = panel.getByRole('button', { name: '문서만 보기' })
  await expect(only).toBeVisible()
  await only.click()
  const narrower = panel.getByRole('button', { name: '패널 좁히기' })
  await expect(narrower).toBeVisible()
  await narrower.click()
  const wider = panel.getByRole('button', { name: '넓게 보기' })
  await expect(wider).toBeVisible()
  await wider.click()
  await expect(only).toBeVisible()

  await panel.getByRole('button', { name: '닫기' }).click()
  await expect(panel).toHaveCount(0)

  await expect(open).toBeVisible()
  await open.click()
  await expect(panel).toBeVisible()
  await expect(open).toHaveCount(0)
})

test('분할 화면에서도 채팅 입력 영역이 찌그러지지 않는다', async ({ page }) => {
  await page.setViewportSize({ width: 1366, height: 768 })
  await signIn(page)
  const session = await page.evaluate(async (fn) => {
    const rows = await eval(fn)('/api/sessions')
    const list = Array.isArray(rows) ? rows : (rows?.items ?? [])
    return list.find((s: { artifactId: string | null }) => s.artifactId) ?? null
  }, AS_USER)
  test.skip(!session, '아티팩트가 붙은 대화가 아직 없습니다.')
  await page.goto(`/s/${session.id}`)
  const prompt = page.getByLabel('프롬프트 입력')
  await expect(prompt).toBeVisible({ timeout: 20_000 })
  const composer = prompt.locator('xpath=ancestor::div[contains(@class,"max-w-3xl")]')
  const box = await composer.boundingBox()
  expect(box?.width).toBeGreaterThanOrEqual(410)
  expect(await composer.evaluate((node) => node.scrollWidth <= node.clientWidth)).toBe(true)
})

test('1280px에서는 아티팩트가 채팅을 밀어 찌그러뜨리지 않고 겹쳐 열린다', async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 800 })
  await signIn(page)
  const session = await page.evaluate(async (fn) => {
    const rows = await eval(fn)('/api/sessions')
    const list = Array.isArray(rows) ? rows : (rows?.items ?? [])
    return list.find((s: { artifactId: string | null }) => s.artifactId) ?? null
  }, AS_USER)
  test.skip(!session, '아티팩트가 붙은 대화가 아직 없습니다.')
  await page.goto(`/s/${session.id}`)
  const panel = page.locator('[data-panel="artifact"]')
  await expect(panel).toBeVisible({ timeout: 20_000 })
  await expect(panel).toHaveCSS('position', 'absolute')
  const box = await panel.boundingBox()
  expect(box?.width).toBeGreaterThan(900)
  expect(await panel.evaluate((node) => node.scrollWidth <= node.clientWidth)).toBe(true)
})

const SECTIONS = [
  {
    id: 'r1',
    heading: '배경',
    level: 1,
    status: 'done',
    content: '전이학습은 적은 표본에서도 쓸 만한 표현을 빌려 온다 [1].',
  },
  {
    id: 'r2',
    heading: '한계',
    level: 1,
    status: 'done',
    content: '도메인이 멀어질수록 빌려 온 표현은 빠르게 쓸모를 잃는다 [9]. 실험 정확도는 87%였다.',
  },
]

test.describe('보고서 패널', () => {
  let reportId = ''
  const title = `패널 확인 보고서 ${Date.now().toString(36)}`

  test.beforeAll(async ({ browser }) => {
    const page = await browser.newPage()
    await signIn(page)
    const report = await post(page, {
      kind: 'report',
      title,
      data: {
        kind: 'report',
        sections: SECTIONS,
        sources: [
          {
            id: 'src1',
            ordinal: 1,
            title: '전이학습 검토 자료',
            author: '김연구',
            publisher: '한국연구원',
            year: '2026',
            url: 'https://example.org/transfer',
            origin: 'web',
            originLabel: '웹 검색',
          },
          {
            id: 'src2',
            ordinal: 2,
            title: '사용하지 않은 후보 자료',
            publisher: '후보 연구소',
            url: '',
            origin: 'file',
            originLabel: '프로젝트 파일',
            quote: '7쪽',
          },
        ],
        research: {
          enabled: true,
          searched: true,
          queries: ['전이학습 표본 효율 연구', '도메인 전이 성능 저하'],
          selected: 2,
          excluded: 3,
          webSelected: 1,
          projectSelected: 1,
          projectExcluded: 2,
        },
        citationStyle: 'APA',
        wordCount: 120,
      },
    })
    reportId = (report as { id: string }).id
    await page.close()
  })

  test.afterAll(async ({ browser }) => {
    if (!reportId) return
    const page = await browser.newPage()
    await signIn(page)
    await remove(page, reportId)
    await page.close()
  })

  test('저장 시점과 목차 진행이 머리말에 함께 보인다', async ({ page }) => {
    await signIn(page)
    const panel = await openPreview(page, title)
    await ribbonTab(page, '검토')
    await expect(panel.getByRole('button', { name: '버전 기록' })).toBeVisible()
    await expect(panel.getByText('저장 버전 v1')).toBeVisible()
    await panel.getByLabel('빠른 도구').getByRole('button', { name: '더보기' }).click()
    await expect(page.getByRole('menuitem', { name: /목차\s*\d+\/2/ })).toBeVisible()
  })

  test('리본 탭은 좌우·Home·End 키로 한 자리에서 이동한다', async ({ page }) => {
    await signIn(page)
    const panel = await openPreview(page, title)
    await ribbonTab(page, '텍스트')
    const menu = panel.getByRole('tablist', { name: '보고서 메뉴' })
    const home = menu.getByRole('tab', { name: '텍스트' })
    await home.focus()
    await expect(home).toHaveAttribute('tabindex', '0')
    await page.keyboard.press('ArrowRight')
    await expect(menu.getByRole('tab', { name: '삽입' })).toHaveAttribute('aria-selected', 'true')
    await page.keyboard.press('End')
    await expect(menu.getByRole('tab', { name: '검토' })).toHaveAttribute('aria-selected', 'true')
    await page.keyboard.press('Home')
    await expect(home).toHaveAttribute('aria-selected', 'true')
    await expect(menu.locator('[role="tab"][tabindex="0"]')).toHaveCount(1)
  })

  test('리본 드롭다운은 버튼 상태를 알리고 메뉴 안에서 초점을 돌려준다', async ({ page }) => {
    await signIn(page)
    const panel = await openPreview(page, title)
    const trigger = panel.getByRole('button', { name: '보고서 색 선택' })
    await trigger.focus()
    await trigger.press('Enter')
    await expect(trigger).toHaveAttribute('aria-expanded', 'true')
    const menu = page.getByRole('menu')
    await expect(menu).toBeVisible()
    const items = menu.getByRole('menuitemcheckbox')
    await expect(items.first()).toBeFocused()
    await page.keyboard.press('ArrowDown')
    await expect(items.nth(1)).toBeFocused()
    await page.keyboard.press('End')
    await expect(items.last()).toBeFocused()
    await page.keyboard.press('Escape')
    await expect(menu).toHaveCount(0)
    await expect(trigger).toBeFocused()
    await expect(trigger).toHaveAttribute('aria-expanded', 'false')
  })

  test('320px 폭에서도 보고서 도구가 읽을 수 있는 크기로 줄을 바꾼다', async ({ page }) => {
    await page.setViewportSize({ width: 320, height: 720 })
    await signIn(page)
    const panel = await openPreview(page, title)
    for (const heading of await panel.locator(`[title="${title}"]`).all()) {
      expect((await heading.boundingBox())?.height).toBeLessThanOrEqual(24)
      await expect(heading).toHaveCSS('white-space', 'nowrap')
    }
    expect(await page.evaluate(async () => (await document.fonts.load('13px Pretendard', '한글')).length > 0)).toBe(true)
    expect(await page.evaluate(async () => (await document.fonts.load('13px Nanum Myeongjo', '한글')).length > 0)).toBe(true)
    // Reading: one header row of full-size icons inside the screen.
    const head = panel.getByLabel('빠른 도구')
    for (const name of [/^검토/, '내려받기', '편집', '더보기', '닫기']) {
      const button = head.getByRole('button', { name, exact: typeof name === 'string' }).first()
      await expect(button).toBeVisible()
      const box = await button.boundingBox()
      expect(box?.height).toBeGreaterThanOrEqual(31.5)
      expect(box?.width).toBeGreaterThanOrEqual(31.5)
      expect((box?.x ?? 0) + (box?.width ?? 0)).toBeLessThanOrEqual(320)
    }
    // Editing: the tab row scrolls rather than wraps, and stays one row.
    await ribbonTab(page, '테마')
    const webMenu = panel.getByRole('tablist', { name: '보고서 메뉴' })
    await expect(webMenu).toHaveCSS('display', 'flex')
    await expect(webMenu).toHaveCSS('overflow-x', 'auto')
    expect((await webMenu.boundingBox())?.height).toBeLessThanOrEqual(40)
    for (const tab of ['텍스트', '삽입', '테마', '검토']) await expect(webMenu.getByRole('tab', { name: tab })).toBeVisible()
    await panel.getByRole('button', { name: '강조색 선택' }).click()
    const designMenu = page.getByRole('menu')
    await expect(designMenu).toBeVisible()
    const designMenuBox = await designMenu.boundingBox()
    expect(designMenuBox?.x).toBeGreaterThanOrEqual(0)
    expect((designMenuBox?.x ?? 0) + (designMenuBox?.width ?? 0)).toBeLessThanOrEqual(320)
    await page.keyboard.press('Escape')
    await head.getByRole('button', { name: '편집', exact: true }).click()
    // At this width the view switch and 목차 fold into ⋯.
    await head.getByRole('button', { name: '더보기' }).click()
    await expect(page.getByRole('menuitem', { name: /목차\s*\d+\/2/ })).toBeVisible()
    await page.getByRole('menuitemcheckbox', { name: '페이지 보기' }).click()
    const preview = panel.getByLabel('실제 페이지 미리보기')
    await expect(preview).toHaveAttribute('data-page-count', /\d+/, { timeout: 30_000 })
    const previewBox = await preview.boundingBox()
    expect(previewBox?.width).toBeLessThanOrEqual(304)
    expect(Number(await preview.getAttribute('data-page-scale'))).toBeLessThan(0.5)

    await panel.getByLabel('빠른 도구').getByRole('button', { name: '편집', exact: true }).click()
    const editPage = panel.getByLabel('보고서 편집 페이지')
    await expect(editPage).toBeVisible()
    // 8px dialog gutters; the document keeps the remaining width.
    expect(await editPage.evaluate((node) => node.clientWidth)).toBeGreaterThanOrEqual(270)
    const toolbar = panel.getByLabel('서체').locator('..')
    expect(await toolbar.evaluate((node) => node.scrollWidth)).toBeGreaterThanOrEqual(await toolbar.evaluate((node) => node.clientWidth))
  })

  test('내용을 유지한 채 보고서 디자인 세 계열을 바꾼다', async ({ page }) => {
    await signIn(page)
    const panel = await openPreview(page, title)
    await expect(panel.getByRole('button', { name: '편집형', exact: true })).toBeVisible()

    const captures: Buffer[] = []
    for (const [buttonName, storedStyle] of [
      ['매거진형', 'poster'],
      ['미니멀', 'minimal'],
      ['편집형', 'editorial'],
    ] as const) {
      const saved = page.waitForResponse((response) => response.url().includes(`/api/artifacts/${reportId}`) && response.request().method() === 'PATCH')
      await panel.getByRole('button', { name: buttonName, exact: true }).click()
      await saved
      await expect(panel.getByRole('button', { name: buttonName, exact: true })).toHaveAttribute('aria-pressed', 'true')
      await expect(panel.getByRole('button', { name: '웹 보기' })).toBeVisible()
      const artifact = await page.evaluate(async ([fn, id]) => await eval(fn as string)(`/api/artifacts/${id}`), [AS_USER, reportId] as const)
      expect((artifact as { data: { design: { visualStyle: string } } }).data.design.visualStyle).toBe(storedStyle)
      captures.push(await panel.screenshot())
    }
    expect(captures[0].equals(captures[1])).toBe(false)
    expect(captures[1].equals(captures[2])).toBe(false)

    await panel.getByRole('button', { name: '보고서 색 선택' }).click()
    const recoloured = page.waitForResponse((response) => response.url().includes(`/api/artifacts/${reportId}`) && response.request().method() === 'PATCH')
    await page.getByRole('menuitemcheckbox', { name: '청록', exact: true }).click()
    await recoloured
    const recolouredReport = await page.evaluate(async ([fn, id]) => await eval(fn as string)(`/api/artifacts/${id}`), [AS_USER, reportId] as const)
    expect((recolouredReport as { data: { design: { accent: string; visualStyle: string } } }).data.design).toMatchObject({ accent: '#0f766e', visualStyle: 'editorial' })
  })

  test('페이지뷰에서 편집을 켜면 내용 편집기가 바로 열린다', async ({ page }) => {
    await signIn(page)
    const panel = await openPreview(page, title)
    await panel.getByLabel('보기 방식').getByRole('button', { name: '페이지 보기' }).click()
    await panel.getByLabel('빠른 도구').getByRole('button', { name: '편집', exact: true }).click()
    await expect(panel.getByLabel('보고서 편집 페이지')).toBeVisible()
    await expect(panel.getByRole('button', { name: '페이지 설정' })).toHaveCount(0)
    await ribbonTab(page, '테마')
    await panel.getByRole('button', { name: '페이지 설정' }).click()
    await expect(panel.getByLabel('페이지 설정 도구')).toBeVisible()
  })

  test('본문을 긁으면 그 대목을 고칠 손잡이가 나온다', async ({ page }) => {
    await signIn(page)
    const panel = await openPreview(page, title)

    const sentence = panel.getByText('도메인이 멀어질수록', { exact: false }).first()
    await expect(sentence).toBeVisible()
    // Polled: the panel refetches its artifact just after opening and may replace the node.
    let box: { x: number; y: number; width: number; height: number } | null = null
    await expect
      .poll(async () => {
        box = await sentence.boundingBox().catch(() => null)
        return box !== null && box.width > 0
      }, { timeout: 15_000 })
      .toBe(true)
    const at = box!
    await page.mouse.move(at.x + 4, at.y + at.height / 2)
    await page.mouse.down()
    await page.mouse.move(at.x + at.width - 4, at.y + at.height / 2, { steps: 12 })
    await page.mouse.up()

    const handle = panel.getByRole('button', { name: '이 부분 수정' })
    await expect(handle).toBeVisible({ timeout: 10_000 })
    await handle.click()

    const note = panel.getByLabel('다시 작성 지침')
    await expect(note).toBeVisible()
    await expect(panel.getByLabel('수정할 부분')).toContainText('도메인이')
    await expect(panel.getByRole('button', { name: '선택 해제' })).toBeVisible()

    await panel.getByRole('button', { name: '선택 해제' }).click()
    await expect(panel.getByRole('button', { name: '선택 해제' })).toHaveCount(0)
    await expect(note).toBeVisible()
  })

  test('너비는 세 자리를 돌고 제자리로 온다', async ({ page }) => {
    await signIn(page)
    const panel = await openPreview(page, title)
    await panel.getByRole('button', { name: '문서만 보기' }).click()
    await panel.getByRole('button', { name: '패널 좁히기' }).click()
    await panel.getByRole('button', { name: '넓게 보기' }).click()
    await expect(panel.getByRole('button', { name: '문서만 보기' })).toBeVisible()
  })

  test('보고서 명령은 머리말과 리본에 한 번만 나타난다', async ({ page }) => {
    await signIn(page)
    const panel = await openPreview(page, title)
    await expect(panel.getByLabel('즐겨찾기')).toHaveCount(0)
    await expect(panel.getByRole('button', { name: '웹 보기' })).toHaveCount(1)
    await expect(panel.getByRole('button', { name: '페이지 보기' })).toHaveCount(1)
    await ribbonTab(page, '검토')
    await expect(panel.getByRole('button', { name: /출처 2/ })).toHaveCount(1)
    await ribbonTab(page, '테마')
    await expect(panel.getByRole('button', { name: '페이지 설정' })).toHaveCount(1)
    await expect(panel.getByRole('button', { name: '내려받기' })).toHaveCount(1)
    await ribbonTab(page, '검토')
    await expect(panel.getByRole('button', { name: /버전 기록/ })).toHaveCount(1)
  })

  test('보고서 변경도 닫기 전에 버릴지 확인한다', async ({ page }) => {
    await signIn(page)
    const panel = await openPreview(page, title)
    await panel.getByLabel('보기 방식').getByRole('button', { name: '페이지 보기' }).click()
    await panel.getByLabel('빠른 도구').getByRole('button', { name: '편집', exact: true }).click()
    const editor = panel.locator('.ProseMirror').first()
    await editor.click()
    await page.keyboard.type('미저장 ')
    await page.keyboard.press('Escape')
    const outerConfirm = page.getByRole('dialog', { name: '저장하지 않은 변경 내용이 있습니다' })
    await expect(outerConfirm).toBeVisible()
    await outerConfirm.getByRole('button', { name: '취소' }).click()
    await expect(editor).toBeVisible()
    await panel.getByLabel('빠른 도구').getByRole('button', { name: '닫기' }).click()
    const confirm = page.getByRole('dialog', { name: '저장하지 않은 변경 내용이 있습니다' })
    await expect(confirm).toBeVisible()
    await confirm.getByRole('button', { name: '취소' }).click()
    await expect(editor).toBeVisible()
    await panel.getByLabel('빠른 도구').getByRole('button', { name: '닫기' }).click()
    await confirm.getByRole('button', { name: '저장하지 않고 닫기' }).click()
    await expect(panel).toHaveCount(0)
  })

  test('페이지 편집 중 다른 저장이 들어오면 덮어쓰지 않고 로컬 편집을 남긴다', async ({ page }) => {
    await signIn(page)
    const panel = await openPreview(page, title)
    await panel.getByLabel('보기 방식').getByRole('button', { name: '페이지 보기' }).click()
    await panel.getByLabel('빠른 도구').getByRole('button', { name: '편집', exact: true }).click()
    const editor = panel.locator('.ProseMirror').first()
    await editor.click()
    await page.keyboard.type('로컬 편집 ')

    await page.evaluate(async ([fn, id]) => {
      const artifact = await eval(fn as string)(`/api/artifacts/${id}`)
      const data = artifact.data
      data.sections[1].content += ' 외부 편집 보존'
      await eval(fn as string)(`/api/artifacts/${id}`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ data, expectedVersion: artifact.version }),
      })
    }, [AS_USER, reportId] as const)

    await panel.getByLabel('빠른 도구').getByRole('button', { name: '저장' }).click()
    await expect(panel.getByText(/다른 곳에서 이미 수정/)).toBeVisible()
    await expect(editor).toContainText('로컬 편집')
    const stored = await page.evaluate(async ([fn, id]) => await eval(fn as string)(`/api/artifacts/${id}`), [AS_USER, reportId] as const)
    expect((stored as { data: { sections: Array<{ content: string }> } }).data.sections[1].content).toContain('외부 편집 보존')
    expect((stored as { data: { sections: Array<{ content: string }> } }).data.sections[0].content).not.toContain('로컬 편집')

    await expect(panel.getByRole('button', { name: '내 편집 내용 복사' })).toBeVisible()
    await panel.getByRole('button', { name: '최신 버전 불러오기' }).click()
    await expect(panel.getByText(/다른 곳에서 이미 수정/)).toHaveCount(0)
    await expect(panel.locator('.ProseMirror').filter({ hasText: '외부 편집 보존' })).toHaveCount(1)
    await expect(editor).not.toContainText('로컬 편집')
  })

  test('원문 편집 중 다른 저장을 덮어쓰지 않고 최신본으로 복구한다', async ({ page }) => {
    await signIn(page)
    const panel = await openPreview(page, title)
    // 원문 편집 is a 웹뷰 button; a styled report may open in 페이지뷰.
    if (await panel.getByLabel('보기 방식').getByRole('button', { name: '웹 보기' }).isVisible().catch(() => false)) {
      await panel.getByLabel('보기 방식').getByRole('button', { name: '웹 보기' }).click()
    }
    await panel.getByLabel('빠른 도구').getByRole('button', { name: '더보기' }).click()
    await page.getByRole('menuitem', { name: /원문 편집/ }).click()
    const source = panel.getByLabel('문서 원본')
    await source.fill(`${await source.inputValue()}\n\n로컬 원문 편집`)

    await page.evaluate(async ([fn, id]) => {
      const artifact = await eval(fn as string)(`/api/artifacts/${id}`)
      const data = artifact.data
      data.sections[1].content += ' 원문 외부 편집 보존'
      await eval(fn as string)(`/api/artifacts/${id}`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ data, expectedVersion: artifact.version }),
      })
    }, [AS_USER, reportId] as const)

    await panel.getByLabel('빠른 도구').getByRole('button', { name: '저장' }).click()
    await expect(panel.getByText(/다른 곳에서 이미 수정/)).toBeVisible()
    await expect(source).toHaveValue(/로컬 원문 편집/)
    await expect(panel.getByRole('button', { name: '내 편집 내용 복사' })).toBeVisible()

    await panel.getByRole('button', { name: '최신 버전 불러오기' }).click()
    await expect(panel.getByText(/다른 곳에서 이미 수정/)).toHaveCount(0)
    await expect(source).toHaveValue(/원문 외부 편집 보존/)
    await expect(source).not.toHaveValue(/로컬 원문 편집/)
  })

  test('Ctrl+S로 보고서 원문 편집을 저장한다', async ({ page }) => {
    await signIn(page)
    const panel = await openPreview(page, title)
    // 원문 편집 is a 웹뷰 button; a styled report may open in 페이지뷰.
    if (await panel.getByLabel('보기 방식').getByRole('button', { name: '웹 보기' }).isVisible().catch(() => false)) {
      await panel.getByLabel('보기 방식').getByRole('button', { name: '웹 보기' }).click()
    }
    await panel.getByLabel('빠른 도구').getByRole('button', { name: '더보기' }).click()
    await page.getByRole('menuitem', { name: /원문 편집/ }).click()
    const source = panel.getByLabel('문서 원본')
    await source.fill(`${await source.inputValue()}\n\n## 키보드 저장\nCtrl+S로 저장한 보고서`)
    const saved = page.waitForResponse((response) => response.url().includes(`/api/artifacts/${reportId}`) && response.request().method() === 'PATCH')
    await source.press('Control+s')
    await saved
    await expect(source).toHaveCount(0)
    await expect(panel.getByText('Ctrl+S로 저장한 보고서')).toBeVisible()
  })

  test('Ctrl+S로 보고서 페이지 편집을 저장한다', async ({ page }) => {
    await signIn(page)
    const panel = await openPreview(page, title)
    await panel.getByLabel('보기 방식').getByRole('button', { name: '페이지 보기' }).click()
    await panel.getByLabel('빠른 도구').getByRole('button', { name: '편집', exact: true }).click()
    const editor = panel.locator('.ProseMirror').first()
    await editor.click()
    await page.keyboard.press('End')
    await page.keyboard.type(' 페이지 키보드 저장')
    const saveButton = panel.getByLabel('빠른 도구').getByRole('button', { name: '저장' })
    await expect(saveButton).toBeVisible()
    // Unsaved edits do not disable the view and design buttons; beforeunload is the guard.
    const webViewButton = panel.getByRole('button').filter({ hasText: /^웹 보기$/ })
    await expect(webViewButton).toBeEnabled()
    await expect(panel.getByRole('button', { name: '편집형', exact: true })).toBeEnabled()
    expect(await page.evaluate(() => window.dispatchEvent(new Event('beforeunload', { cancelable: true })))).toBe(false)
    const saved = page.waitForResponse((response) => response.url().includes(`/api/artifacts/${reportId}`) && response.request().method() === 'PATCH')
    await editor.press('Control+s')
    await saved
    await expect(saveButton).toHaveCount(0)
    expect(await page.evaluate(() => window.dispatchEvent(new Event('beforeunload', { cancelable: true })))).toBe(true)
    const stored = await page.evaluate(async ([fn, id]) => await eval(fn as string)(`/api/artifacts/${id}`), [AS_USER, reportId] as const)
    expect((stored as { data: { sections: Array<{ content: string }> } }).data.sections[0].content).toContain('페이지 키보드 저장')
  })

  test('웹뷰로 넘어가면 쓰던 것이 먼저 저장된다', async ({ page }) => {
    await signIn(page)
    const panel = await openPreview(page, title)
    await panel.getByLabel('보기 방식').getByRole('button', { name: '페이지 보기' }).click()
    await panel.getByLabel('빠른 도구').getByRole('button', { name: '편집', exact: true }).click()
    const editor = panel.locator('.ProseMirror').first()
    await editor.click()
    await page.keyboard.press('End')
    await page.keyboard.type(' 넘어가며 저장')
    const saved = page.waitForResponse((response) => response.url().includes(`/api/artifacts/${reportId}`) && response.request().method() === 'PATCH')
    await panel.getByRole('button').filter({ hasText: /^웹 보기$/ }).click()
    await saved
    const stored = await page.evaluate(async ([fn, id]) => await eval(fn as string)(`/api/artifacts/${id}`), [AS_USER, reportId] as const)
    expect((stored as { data: { sections: Array<{ content: string }> } }).data.sections[0].content).toContain('넘어가며 저장')
  })

  test('이전 보고서를 확인 후 복원하고 바로 다시 편집한다', async ({ page }) => {
    await signIn(page)
    const before = await page.evaluate(async ([fn, id]) => await eval(fn as string)(`/api/artifacts/${id}`), [AS_USER, reportId] as const) as { version: number; data: { sections: typeof SECTIONS } }
    const changed = structuredClone(before.data)
    changed.sections[0].content += ' 복원하면 사라질 보고서 문장'
    ;[changed.sections[0], changed.sections[1]] = [changed.sections[1], changed.sections[0]]
    await page.evaluate(async ([fn, id, data, version]) => await eval(fn as string)(`/api/artifacts/${id}`, {
      method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ data, expectedVersion: version }),
    }), [AS_USER, reportId, changed, before.version] as const)

    const panel = await openPreview(page, title)
    // 원문 편집 is a 웹뷰 button; a styled report may open in 페이지뷰.
    if (await panel.getByLabel('보기 방식').getByRole('button', { name: '웹 보기' }).isVisible().catch(() => false)) {
      await panel.getByLabel('보기 방식').getByRole('button', { name: '웹 보기' }).click()
    }
    await panel.getByLabel('빠른 도구').getByRole('button', { name: '더보기' }).click()
    await page.getByRole('menuitem', { name: /원문 편집/ }).click()
    await panel.getByLabel('문서 원본').fill('저장하지 않은 보고서 편집')
    // 버전 기록 from the header's ⋯: the source editor stays open with its draft.
    await panel.getByLabel('빠른 도구').getByRole('button', { name: '더보기' }).click()
    await page.getByRole('menuitem', { name: /버전 기록/ }).click()
    const history = page.getByRole('dialog', { name: '버전 기록' })
    await history.getByRole('button', { name: `v${before.version} 내용 보기` }).click()
    await expect(history.getByLabel(`v${before.version} 내용 미리보기`)).toContainText(before.data.sections[0].content.replace(/<[^>]*>/g, ' ').replace(/\s+/g, ' ').trim())
    await expect(history.getByLabel('현재 버전과 변경 내용 비교')).toContainText('수정 1절')
    await expect(history.getByLabel('현재 버전과 변경 내용 비교')).toContainText('이동 2절')
    await history.getByRole('button', { name: `v${before.version} 복원` }).click()
    const confirm = page.getByRole('dialog', { name: `v${before.version} 버전을 복원할까요?` })
    await expect(confirm).toContainText('저장하지 않은 변경 내용은 사라집니다')
    await confirm.getByRole('button', { name: '이 버전 복원' }).click()
    await expect(panel.getByLabel('문서 원본')).toHaveCount(0)
    await expect(panel.getByText('복원하면 사라질 보고서 문장')).toHaveCount(0)

    // 원문 편집 is a 웹뷰 button; a styled report may open in 페이지뷰.
    if (await panel.getByLabel('보기 방식').getByRole('button', { name: '웹 보기' }).isVisible().catch(() => false)) {
      await panel.getByLabel('보기 방식').getByRole('button', { name: '웹 보기' }).click()
    }
    await panel.getByLabel('빠른 도구').getByRole('button', { name: '더보기' }).click()
    await page.getByRole('menuitem', { name: /원문 편집/ }).click()
    const source = panel.getByLabel('문서 원본')
    await source.fill(`${await source.inputValue()}\n\n## 복원 뒤 재저장\n정상 저장 확인`)
    await panel.getByLabel('빠른 도구').getByRole('button', { name: '저장' }).click()
    await expect(source).toHaveCount(0)
  })

  test('출처에서 사용된 절과 사용되지 않은 자료를 구별하고 본문으로 돌아간다', async ({ page }) => {
    await signIn(page)
    const panel = await openPreview(page, title)
    await ribbonTab(page, '검토')
    await expect(panel.getByRole('button', { name: /출처 2 · 확인 2/ })).toBeVisible()
    await panel.getByRole('button', { name: '내려받기' }).click()
    await expect(page.getByText('내보내기 전 근거 확인 2건')).toBeVisible()
    await page.getByRole('menuitem', { name: '근거 먼저 확인' }).click()

    await expect(panel.getByText('본문에서 사용')).toHaveCount(2)
    await expect(panel.getByText('인용되지 않음')).toBeVisible()
    await expect(panel.getByText('자료 1/2개 사용')).toBeVisible()
    await expect(panel.getByText('목록에 없는 인용: [9]')).toBeVisible()
    await expect(panel.getByText('근거 표시가 필요한 수치 문장 1개')).toBeVisible()
    await expect(panel.getByRole('button', { name: '한계', exact: true })).toBeVisible()
    await panel.getByRole('button', { name: '배경', exact: true }).click()
    await expect(panel.getByText('전이학습은 적은 표본에서도', { exact: false })).toBeVisible()
    await expect(panel.getByRole('heading', { name: '참고문헌' })).toHaveCount(0)
  })

  test('직접 확인한 자료를 추가하고 미사용 자료만 정리한다', async ({ page }) => {
    await signIn(page)
    const panel = await openPreview(page, title)
    await ribbonTab(page, '검토')
    await panel.getByRole('button', { name: '출처' }).click()
    await expect(panel.getByTestId('research-log')).toContainText('검색어 2개 · 채택 2건 · 제외 3건')
    await expect(panel.getByTestId('research-log')).toContainText('전이학습 표본 효율 연구')
    await expect(panel.getByTestId('research-log')).toContainText('프로젝트 자료 1건 사용')
    await expect(panel.getByTestId('research-log')).toContainText('분량 초과로 2건 제외')
    await expect(panel.getByText('프로젝트 파일')).toBeVisible()
    await expect(panel.getByText('7페이지')).toBeVisible()
    await panel.getByRole('button', { name: '자료 추가' }).click()

    const modal = page.getByRole('dialog', { name: '참고 자료 추가' })
    await modal.getByLabel('자료 제목').fill('직접 확인한 기관 자료')
    await modal.getByLabel('원문 주소').fill('https://example.org/manual')
    await modal.getByLabel('발행처').fill('공식 기관')
    await modal.getByRole('button', { name: '추가', exact: true }).click()
    await expect(modal).toHaveCount(0)
    await expect(panel.getByText('직접 확인한 기관 자료')).toBeVisible()
    await expect(panel.getByText('직접 추가')).toBeVisible()

    await panel.getByRole('button', { name: '직접 확인한 기관 자료 자료 삭제' }).click()
    await expect(panel.getByText('직접 확인한 기관 자료')).toHaveCount(0)
    // A cited source has no delete button.
    await expect(panel.getByRole('button', { name: '전이학습 검토 자료 자료 삭제' })).toHaveCount(0)
  })

  test('인용 형식을 바꾸면 참고문헌과 저장 데이터가 함께 바뀐다', async ({ page }) => {
    await signIn(page)
    const panel = await openPreview(page, title)
    await ribbonTab(page, '검토')
    await panel.getByRole('button', { name: '출처' }).click()

    await expect(panel.getByText('김연구. (2026). 전이학습 검토 자료')).toBeVisible()
    const saved = page.waitForResponse(
      (response) =>
        response.url().includes(`/api/artifacts/${reportId}`) &&
        response.request().method() === 'PATCH',
    )
    await panel.getByRole('button', { name: '인용 형식' }).click()
    await page.getByRole('menuitemcheckbox', { name: 'IEEE' }).click()
    await saved

    await expect(panel.getByText('[1] 김연구, “전이학습 검토 자료.”')).toBeVisible()
    const stored = await page.evaluate(
      async ([fn, id]) => await eval(fn as string)(`/api/artifacts/${id}`),
      [AS_USER, reportId] as const,
    )
    expect((stored as { data: { citationStyle: string } }).data.citationStyle).toBe('IEEE')
  })
})
