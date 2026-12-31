import { expect, test } from '@playwright/test'
import { conversationRows, hubFixture, installedConnectors, myAgents, mySkills, storeAgents } from './customize-fixture'
import { viewport } from './project'

/** 「사용자 지정」 hub: agents, skills, connectors; tab, view, search, filter and sort live in the URL; old addresses redirect. */

test.use({ serviceWorkers: 'block' })

test('tabs, 내 항목 / 탐색, search, filter and sort are kept in the address', { tag: '@phone' }, async ({ page }, testInfo) => {
  const state = await hubFixture(page, testInfo)
  const phone = viewport(testInfo) === 'phone'
  await page.goto('/customize')
  await expect(page.getByRole('heading', { level: 1, name: '사용자 지정' })).toBeVisible({ timeout: 15_000 })
  // The person has agents of their own, so the hub opens on 내 항목.
  await expect(page.getByRole('tab', { name: '에이전트' })).toHaveAttribute('aria-selected', 'true')
  await expect(page.getByRole('button', { name: '내 항목' })).toHaveAttribute('aria-pressed', 'true')
  await expect(page.getByTestId('item-card')).toHaveCount(myAgents.length, { timeout: 15_000 })
  // The card carries no slug, model, temperature or tool badges.
  const first = page.getByTestId('item-card').first()
  await expect(first).not.toContainText('@a111')
  await expect(first).not.toContainText('temp')
  await expect(first).toContainText('12회 사용')

  await page.getByRole('button', { name: '탐색' }).click()
  await expect(page).toHaveURL(/tab=agents/)
  await expect(page).toHaveURL(/view=explore/)
  await expect(page.getByTestId('hub-banner')).toHaveCount(0)
  await expect(page.getByRole('region', { name: '추천', exact: true })).toHaveCount(0)
  // One 공유된 에이전트 group, most added first, each under its maker.
  const shared = page.getByRole('region', { name: '공유된 에이전트', exact: true })
  await expect(shared).toContainText(storeAgents[0].name)
  await expect(page.getByRole('region', { name: '새 에이전트', exact: true })).toHaveCount(0)
  await expect(shared.getByTestId('item-card').first()).toContainText('제작: 공식 · 42회 추가')
  await expect(shared.getByTestId('item-card').nth(1)).toContainText('제작: 김동료')

  if (phone) await page.getByRole('button', { name: '검색', exact: true }).click()
  await page.getByRole('searchbox', { name: '검색' }).fill('보도')
  await expect(page).toHaveURL(/q=%EB%B3%B4%EB%8F%84/)
  await expect(page.getByTestId('item-card')).toHaveCount(1, { timeout: 15_000 })
  await page.getByRole('searchbox', { name: '검색' }).fill('')

  if (phone) {
    await page.getByRole('button', { name: '필터 · 정렬' }).click()
    const sheet = page.getByRole('dialog', { name: '필터 · 정렬' })
    await sheet.getByRole('button', { name: '보고서' }).click()
    await sheet.getByRole('button', { name: '이름' }).click()
    await sheet.getByRole('button', { name: '완료' }).click()
  } else {
    await page.getByRole('button', { name: '필터' }).click()
    await page.getByRole('menuitemcheckbox', { name: '보고서' }).click()
    await page.keyboard.press('Escape')
    await page.getByRole('button', { name: /^정렬/ }).click()
    await page.getByRole('menuitemcheckbox', { name: '이름' }).click()
  }
  await expect(page).toHaveURL(/kind=report/)
  await expect(page).toHaveURL(/sort=name/)
  // A filter flattens 탐색 into one grid, ordered by name.
  await expect(page.getByTestId('item-card')).toHaveCount(2, { timeout: 15_000 })
  await expect(page.getByTestId('item-card').first()).toContainText('보도자료 초안')

  // A reload keeps all of it.
  await page.reload()
  await expect(page.getByTestId('item-card')).toHaveCount(2, { timeout: 15_000 })

  // Agents alone until 「고급」 opens skills and connections; no 워크플로, 메모리, 양식 or 디자인 tab.
  const strip = page.getByRole('tablist', { name: '사용자 지정' })
  const advanced = page.getByRole('button', { name: '고급', exact: true })
  await expect(strip.getByRole('tab')).toHaveText(['에이전트'])
  await advanced.click()
  await expect(strip.getByRole('tab')).toHaveText(['에이전트', '스킬', '서비스 연결'])
  await expect(page.getByText(/워크플로|작동 단계/)).toHaveCount(0)
  // Closed from another tab, it goes back to agents.
  await strip.getByRole('tab', { name: '스킬' }).click()
  await advanced.click()
  await expect(strip.getByRole('tab')).toHaveText(['에이전트'])
  await expect(strip.getByRole('tab')).toHaveAttribute('aria-selected', 'true')
  await advanced.click()

  // 묶음 live with the agents that tick them.
  await page.getByRole('button', { name: '내 항목' }).click()
  await page.getByTestId('bundles-link').click()
  await expect(page).toHaveURL(/\/customize\/bundles$/)
  await expect(page.getByRole('region', { name: '기본 제공 묶음' }).getByTestId('bundle-card')).toHaveText([
    /쓰기 전에 준비하기/, /다 쓴 뒤 검토하기/, /마무리하기/])
  await expect(page.getByRole('region', { name: '내 묶음' })).toContainText('두 번 검토하고 PDF로')
  await page.goBack()

  await page.getByRole('tab', { name: '서비스 연결' }).click()
  // Same frame as agents and skills: 내 항목 / 탐색 segment.
  await expect(page.getByRole('button', { name: '내 항목', exact: true })).toBeVisible()
  // The catalogue is one flat list, official first: no category headings, no category chips.
  await page.getByRole('button', { name: '탐색', exact: true }).click()
  const catalog = page.getByTestId('connector-catalog')
  await expect(catalog).toBeVisible()
  await expect(catalog).toContainText('YouTube')
  expect((await catalog.textContent())!.indexOf('YouTube')).toBeLessThan((await catalog.textContent())!.indexOf('arXiv'))
  await expect(page.getByRole('heading', { name: /^(미디어|연구|기본)$/ })).toHaveCount(0)
  await expect(catalog.getByText('미디어', { exact: true })).toHaveCount(0)
  await expect(catalog.getByText('stdio', { exact: true })).toHaveCount(0)

  expect(state.problems).toEqual([])
  expect(state.unexpected).toEqual([])
})

test('a skill kept only as a part is hidden until 숨김 포함, and then marked', async ({ page }, testInfo) => {
  const state = await hubFixture(page, testInfo, { admin: true, hiddenSkill: true })
  await page.goto('/customize?tab=skills&view=mine')
  await expect(page.getByTestId('item-card')).toHaveCount(mySkills.length, { timeout: 15_000 })
  await expect(page.getByTestId('item-card').filter({ hasText: '글자 수 맞춤' })).toHaveCount(0)
  const toggle = page.getByTestId('show-hidden')
  await expect(toggle).toHaveAttribute('aria-pressed', 'false')
  await toggle.click()
  await expect(page).toHaveURL(/hidden=1/)
  const hidden = page.getByTestId('item-card').filter({ hasText: '글자 수 맞춤' })
  await expect(hidden).toHaveCount(1)
  await expect(hidden.getByTestId('item-hidden')).toHaveText('숨김')
  // The choice holds on 탐색; turned off, 탐색 leaves it out too.
  await page.getByRole('button', { name: '탐색' }).click()
  await expect(page.getByTestId('item-card').filter({ hasText: '글자 수 맞춤' }).first()).toBeVisible()
  await page.getByTestId('show-hidden').click()
  await expect(page.getByTestId('item-card').filter({ hasText: '글자 수 맞춤' })).toHaveCount(0)
  expect(state.problems).toEqual([])
})

test('a shipped skill is the administrator\'s shared skill, and a copy is the person\'s own', async ({ page }, testInfo) => {
  const state = await hubFixture(page, testInfo)
  await page.goto('/customize?tab=skills&view=explore')
  // An administrator's shared skill reads 「공식」, as their agents do; a copy says where it came from.
  await expect(page.getByTestId('item-card').filter({ hasText: '견적 계산' }).first()).toContainText('제작: 공식', { timeout: 15_000 })
  await page.goto('/customize?tab=skills&view=mine')
  const copy = page.getByTestId('item-card').filter({ hasText: '데이터 분석' })
  await expect(copy).toContainText('내가 수정함 · 원본: 공식', { timeout: 15_000 })
  await page.goto(`/customize/skills/${mySkills[0].id}`)
  await expect(page.getByRole('button', { name: '편집' })).toBeVisible({ timeout: 15_000 })
  await page.getByRole('button', { name: '더 보기' }).click()
  await expect(page.getByRole('menuitem', { name: '공유' })).toBeVisible()
  await expect(page.getByRole('menuitem', { name: '삭제' })).toBeVisible()
  expect(state.problems).toEqual([])
})

test('a tab with nothing of the person\'s own opens on 탐색', async ({ page }, testInfo) => {
  const state = await hubFixture(page, testInfo, { emptyMine: true })
  await page.goto('/customize?tab=agents')
  await expect(page.getByRole('region', { name: '공유된 에이전트', exact: true })).toBeVisible({ timeout: 15_000 })
  await expect(page.getByRole('button', { name: '탐색' })).toHaveAttribute('aria-pressed', 'true')
  expect(state.unexpected).toEqual([])
})

test('탐색 says it is loading, not empty, until the lists answer, and shows each card once', async ({ page }, testInfo) => {
  const state = await hubFixture(page, testInfo, { listDelayMs: 1500 })
  for (const tab of ['agents', 'skills']) {
    await page.goto(`/customize?tab=${tab}&view=explore`)
    await expect(page.getByRole('status').filter({ hasText: '불러오는 중' })).toBeVisible()
    await expect(page.getByText(/공유된 .* 항목이 없습니다/)).toHaveCount(0)
    await expect(page.getByRole('status').filter({ hasText: '불러오는 중' })).toHaveCount(0, { timeout: 15_000 })
    // A card in 가장 많이 추가된 is not repeated under 새.
    const cards = page.getByTestId('item-card')
    await expect(cards.first()).toBeVisible()
    const keys = await cards.evaluateAll((rows) => rows.map((row) => row.getAttribute('data-item')))
    expect(new Set(keys).size).toBe(keys.length)
  }
  expect(state.unexpected).toEqual([])
})

const redirects: [string, RegExp][] = [
  ['/agents', /\/customize\?tab=agents$/],
  ['/skills', /\/customize\?tab=skills$/],
  ['/connectors', /\/customize\?tab=connectors$/],
  // Workflows became each agent's 진행 과정.
  ['/pipelines', /\/customize\?tab=agents$/],
  ['/pipelines?tab=shipped&agent=a3333333333333333333333333333333', /\/customize\?tab=agents$/],
  ['/pipelines/p1111111111111111111111111111111', /\/customize\?tab=agents$/],
  ['/customize/workflows/p1111111111111111111111111111111', /\/customize\?tab=agents$/],
  ['/customize?tab=workflows', /\/customize\?tab=agents$/],
  // Templates are picked in the agent form and the composer.
  ['/customize?tab=templates', /\/customize\?tab=agents$/],
  // Themes and memory live in 설정.
  ['/designs', /\/settings$/],
  ['/memory', /\/settings\/memory$/],
  ['/customize?tab=memory', /\/settings\/memory$/],
]

test('every old address lands where its screen went', async ({ page }, testInfo) => {
  const state = await hubFixture(page, testInfo)
  for (const [from, to] of redirects) {
    await page.goto(from)
    await expect(page, from).toHaveURL(to, { timeout: 15_000 })
  }
  await page.goto('/memory')
  await expect(page.getByRole('navigation', { name: '설정 메뉴' }).getByRole('link', { name: '메모리' })).toHaveAttribute('aria-current', 'page')
  await expect(page.getByRole('button', { name: '새 메모리' })).toBeVisible()
  expect(state.problems).toEqual([])
})

test('account menu: one 사용자 지정 item, 대화 기록 beside it, 계정 unchanged; the sidebar keeps three', { tag: '@phone' }, async ({ page }, testInfo) => {
  const state = await hubFixture(page, testInfo)
  await page.goto('/customize')
  await expect(page.getByRole('heading', { level: 1, name: '사용자 지정' })).toBeVisible({ timeout: 15_000 })
  if (viewport(testInfo) === 'phone') await page.getByRole('button', { name: '사이드바 열기·닫기' }).click()
  await expect(page.locator('aside nav').first().getByRole('link')).toHaveText(['새 대화', '프로젝트', '파일함'])
  await page.getByRole('button', { name: /^계정 메뉴/ }).filter({ visible: true }).first().click()
  const menu = page.getByRole('menu')
  const names = (await menu.getByRole('menuitem').allTextContents()).map((n) => n.replace(/(Ctrl|⌘) \/$/, '').trim())
  expect(names).toEqual(['사용자 지정', '대화 기록', '설정', '사용량', '공지사항', '문의·신고',
    // no keyboard on a phone
    ...(viewport(testInfo) === 'phone' ? [] : ['키보드 단축키']), 'AI 에이전트 연동', 'API 연동', '로그아웃'])
  for (const gone of ['에이전트', '스킬', '워크플로', '서비스 연결', '메모리', '디자인']) {
    await expect(menu.getByRole('menuitem', { name: gone, exact: true })).toHaveCount(0)
  }
  await menu.getByRole('menuitem', { name: '사용자 지정' }).click()
  await expect(page).toHaveURL(/\/customize$/)
  expect(state.problems).toEqual([])
})

test('sidebar: pinned, then the 15 most recent, then 모든 대화 보기; the box opens search', { tag: '@phone' }, async ({ page }, testInfo) => {
  const state = await hubFixture(page, testInfo, { conversations: 40 })
  const rows = conversationRows(40)
  const old = rows[33]
  await page.goto('/customize')
  if (viewport(testInfo) === 'phone') await page.getByRole('button', { name: '사이드바 열기·닫기' }).click()
  const side = page.locator('aside')
  await expect(side.getByText('고정됨')).toBeVisible({ timeout: 15_000 })
  // Day headings (오늘 · 어제 · 이번 주 · 이전) group the recent list.
  await expect(side.getByRole('heading', { name: /^(오늘|어제|이번 주|이전)$/ }).first()).toBeVisible()
  // 1 pinned + 15 recent.
  await expect(side.getByRole('link', { name: /^대화 \d+$/ })).toHaveCount(16)
  await expect(side.getByRole('link', { name: old.title, exact: true })).toHaveCount(0)
  await expect(side.getByRole('link', { name: '모든 대화 보기' })).toHaveAttribute('href', '/history')

  // The 검색 box opens the search dialog (search-dialog.spec.ts covers what it finds).
  await side.getByRole('button', { name: '대화 빠른 검색' }).click()
  await expect(page.getByRole('dialog', { name: '검색' })).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(page.getByRole('dialog', { name: '검색' })).toHaveCount(0)

  // An older conversation, once open, stays in view.
  await page.goto(`/s/${old.id}`)
  if (viewport(testInfo) === 'phone') await page.getByRole('button', { name: '사이드바 열기·닫기' }).click()
  await expect(side.getByRole('link', { name: old.title, exact: true })).toBeVisible({ timeout: 15_000 })
  await side.getByRole('link', { name: '모든 대화 보기' }).click()
  await expect(page).toHaveURL(/\/history$/)
  expect(state.problems).toEqual([])
})

test('묶음 만들기 opens the bundle editor, its items from the same steps 직접 구성 offers', async ({ page }, testInfo) => {
  test.skip(viewport(testInfo) !== 'desktop')
  const state = await hubFixture(page, testInfo)
  await page.goto('/customize?tab=agents&view=mine')
  await page.getByRole('button', { name: '고급', exact: true }).click()
  await page.getByRole('button', { name: '추가', exact: true }).filter({ visible: true }).first().click()
  await page.getByRole('menuitem', { name: '묶음 만들기' }).click()
  await expect(page).toHaveURL(/\/customize\/bundles\?new=1$/)
  const editor = page.getByTestId('bundle-editor')
  await expect(editor).toBeVisible()
  await editor.getByLabel('묶음 이름').fill('검토 두 번')
  await editor.getByRole('button', { name: '단계 추가' }).click()
  await page.getByRole('dialog', { name: '단계 추가' }).getByRole('button', { name: /이 에이전트/ }).click()
  await page.getByRole('button', { name: '저장', exact: true }).click()
  await expect.poll(() => state.calls.find((c) => c.method === 'POST' && c.path === '/bundles')?.body).toMatchObject({
    name: '검토 두 번', stages: [{ kind: 'agent', ref: '@self' }],
  })
  expect(state.unexpected).toEqual([])
})

test('a built-in connector is marked and can be switched off, not removed', async ({ page }, testInfo) => {
  const state = await hubFixture(page, testInfo, { connectors: installedConnectors })
  await page.goto('/customize?tab=connectors')
  const list = page.getByTestId('connector-list')
  const time = list.locator('[data-connector="time"]')
  const wiki = list.locator('[data-connector="wiki"]')
  await expect(time).toContainText('기본 제공', { timeout: 15_000 })
  await expect(wiki).not.toContainText('기본 제공')
  // Not pickable for bulk removal; the switch stays.
  await expect(time.getByRole('checkbox', { name: /선택/ })).toHaveCount(0)
  await expect(wiki.getByRole('checkbox', { name: /선택/ })).toHaveCount(1)
  await expect(time.getByRole('switch', { name: '시간 사용' })).toBeVisible()
  await time.getByRole('button', { name: /시간/ }).first().click()
  const dialog = page.getByRole('dialog')
  await expect(dialog).toContainText('기본 제공 서비스는 제거할 수 없습니다')
  await expect(dialog.getByRole('button', { name: '제거', exact: true })).toHaveCount(0)
  await page.keyboard.press('Escape')
  await expect(dialog).toHaveCount(0)
  await wiki.getByRole('button', { name: /사내 위키/ }).first().click()
  await expect(page.getByRole('dialog').getByRole('button', { name: '제거' })).toBeVisible()
  expect(state.problems).toEqual([])
  expect(state.unexpected).toEqual([])
})

test('a server from the store is installed as a reference and lands in 내 항목 with its sharer named', async ({ page }, testInfo) => {
  const state = await hubFixture(page, testInfo, { connectors: installedConnectors })
  await page.goto('/customize?tab=connectors&view=explore')
  const store = page.getByTestId('connector-catalog')
  const arxiv = store.locator('[data-connector="arxiv"]')
  await expect(arxiv).toContainText('김하나님이 공유', { timeout: 15_000 })
  // An official server names no person.
  await expect(store.locator('[data-connector="youtube"]')).not.toContainText('님이 공유')
  await expect(store.locator('[data-connector="youtube"]')).toContainText('공식')
  await arxiv.getByRole('button', { name: '추가' }).click()
  await expect(arxiv.getByRole('button', { name: '설치됨' })).toBeDisabled()
  expect(state.calls.find((c) => c.method === 'POST' && c.path === '/connectors/install/o-arxiv')?.body).toMatchObject({ env: {} })

  // A server that asks for credentials opens the form first; install is by id with what was typed.
  await store.locator('[data-connector="notes"]').getByRole('button', { name: '추가' }).click()
  const form = page.getByRole('dialog', { name: /회의록 검색/ })
  await expect(form.getByRole('button', { name: '연결', exact: true })).toBeDisabled()
  await form.getByLabel('회의록 토큰').fill('tok-1')
  await form.getByRole('button', { name: '연결', exact: true }).click()
  await expect.poll(() => state.calls.find((c) => c.path === '/connectors/install/o-notes')?.body).toMatchObject({ env: { NOTES_TOKEN: 'tok-1' } })

  await page.getByRole('button', { name: '내 항목', exact: true }).click()
  const mine = page.getByTestId('connector-list').locator('[data-connector="arxiv"]')
  await expect(mine).toBeVisible()
  await mine.getByRole('button', { name: /arXiv/ }).first().click()
  const dialog = page.getByRole('dialog')
  await expect(dialog.getByTestId('connector-origin')).toHaveText('김하나님이 공유한 서버')
  // The address stays with the shared server; a reference is not the person's to share.
  await expect(dialog.getByText('엔드포인트')).toHaveCount(0)
  await expect(dialog.getByTestId('connector-share')).toHaveCount(0)
  expect(state.problems).toEqual([])
  expect(state.unexpected).toEqual([])
})

test('a server the person added is shared from its detail, and the card then says so', async ({ page }, testInfo) => {
  const state = await hubFixture(page, testInfo, { connectors: installedConnectors })
  await page.goto('/customize?tab=connectors&view=mine')
  const wiki = page.getByTestId('connector-list').locator('[data-connector="wiki"]')
  await expect(wiki).toBeVisible({ timeout: 15_000 })
  await expect(wiki).not.toContainText('공유 중')
  await wiki.getByRole('button', { name: /사내 위키/ }).first().click()
  const share = page.getByRole('dialog').getByTestId('connector-share')
  await expect(share.getByRole('button', { name: '공유 안 함' })).toHaveAttribute('aria-pressed', 'true')
  // Only an administrator sees shared values, the tool-address key and the default switch.
  await expect(page.getByTestId('connector-admin-share')).toHaveCount(0)
  await share.getByRole('button', { name: '우리 조직과 공유' }).click()
  await share.getByRole('button', { name: '인증 정보 추가' }).click()
  await share.getByLabel('변수 이름').fill('wiki_token')
  await share.getByLabel('표시 이름').fill('위키 토큰')
  await share.getByRole('button', { name: '공유 설정 저장' }).click()
  await expect.poll(() => state.calls.find((c) => c.method === 'PATCH' && c.path === '/connectors/n2')?.body).toMatchObject({
    visibility: 'org', requiredEnv: [{ key: 'WIKI_TOKEN', label: '위키 토큰', hint: '', secret: true }],
  })
  await page.keyboard.press('Escape')
  await expect(wiki).toContainText('공유 중')
  // A shared server is deleted only after the sharing ends.
  await wiki.getByRole('button', { name: /사내 위키/ }).first().click()
  const dialog = page.getByRole('dialog')
  await expect(dialog).toContainText('공유를 중지한 뒤 제거할 수 있습니다')
  await expect(dialog.getByRole('button', { name: '제거', exact: true })).toHaveCount(0)
  expect(state.problems).toEqual([])
  expect(state.unexpected).toEqual([])
})

test('stopping the sharing of a server others use asks first, and says how many use it', async ({ page }, testInfo) => {
  const shared = { ...installedConnectors[1], visibility: 'org', installs: 3, requiredEnv: [] }
  const state = await hubFixture(page, testInfo, { connectors: [installedConnectors[0], shared], admin: true })
  await page.goto('/customize?tab=connectors&view=mine')
  const wiki = page.getByTestId('connector-list').locator('[data-connector="wiki"]')
  await wiki.getByRole('button', { name: /사내 위키/ }).first().click()
  const detail = page.getByRole('dialog', { name: '사내 위키' })
  await expect(detail.getByTestId('connector-installs')).toHaveText('3명이 이 서버를 사용하고 있습니다.')
  // The administrator's own server also carries the shared values, tool-address key and default switch.
  await expect(detail.getByTestId('connector-admin-share')).toBeVisible()
  await expect(detail.getByTestId('connector-default')).toBeEnabled()
  await detail.getByRole('button', { name: '공유 안 함' }).click()
  await detail.getByRole('button', { name: '공유 설정 저장' }).click()
  const confirm = page.getByRole('dialog', { name: '공유를 중지할까요?' })
  await expect(confirm).toContainText('3명이 사용 중입니다. 공유를 중지하면 이 사용자들은 서버를 더 이상 사용할 수 없습니다.')
  expect(state.calls.some((c) => c.method === 'PATCH' && c.path === '/connectors/n2')).toBe(false)
  await confirm.getByRole('button', { name: '공유 중지' }).click()
  await expect.poll(() => state.calls.find((c) => c.method === 'PATCH' && c.path === '/connectors/n2')?.body).toMatchObject({ visibility: 'private' })
  expect(state.problems).toEqual([])
  expect(state.unexpected).toEqual([])
})

test('a reference whose sharing ended cannot run and can only be removed', async ({ page }, testInfo) => {
  const gone = { ...installedConnectors[1], id: 'g1', name: '옛 서버', slug: 'old', endpoint: '', originId: 'o-old', originGone: true, status: 'error' }
  const state = await hubFixture(page, testInfo, { connectors: [gone] })
  await page.goto('/customize?tab=connectors&view=mine')
  const card = page.getByTestId('connector-list').locator('[data-connector="old"]')
  await expect(card).toContainText('공유가 종료되어 사용할 수 없습니다', { timeout: 15_000 })
  await expect(card.getByRole('switch')).toHaveCount(0)
  await expect(card.getByRole('button', { name: '다시 연결' })).toHaveCount(0)
  await card.getByRole('button', { name: '제거' }).click()
  await expect(card).toHaveCount(0)
  expect(state.calls.some((c) => c.method === 'DELETE' && c.path === '/connectors/g1')).toBe(true)
  expect(state.unexpected).toEqual([])
})

test('a card keeps 지금 사용 in words and inside the screen, a phone included', { tag: '@phone' }, async ({ page }, testInfo) => {
  const state = await hubFixture(page, testInfo)
  await page.goto('/customize?tab=agents&view=explore')
  const card = page.getByTestId('item-card').first()
  await expect(card).toBeVisible({ timeout: 15_000 })
  const name = (await card.getByRole('button').first().textContent())!.trim()
  const button = card.getByRole('button', { name: `${name} 바로 사용` })
  await expect(button).toContainText('지금 사용')
  await expect(button).toBeInViewport({ ratio: 1 })
  const width = await button.evaluate((el) => el.getBoundingClientRect().width)
  expect(width).toBeGreaterThan(48)
  expect(state.unexpected).toEqual([])
})
