import type { Page, TestInfo } from '@playwright/test'
import { shellRead } from './shell-mocks'

/**
 * The composer against fixture data only; every send body is recorded and anything
 * unmocked lands in `unexpected`.
 */

export const at = '2026-10-09T07:00:00.000Z'
export const chatId = 'c0000000000000000000000000000001'
export const question = '이번 분기 지원 사업 공고를 세 줄로 정리해 줘.'
export const answer = [
  '이번 분기 공고는 세 가지로 정리됩니다.',
  '',
  '1. **신청 기간**은 10월 14일부터 11월 8일까지이며, 온라인 접수만 받습니다. 마감일 18시 이후 제출분은 받지 않습니다.',
  '2. **지원 대상**은 설립 7년 이내 기업으로, 공동 신청은 최대 세 기관까지 허용합니다.',
  '3. **평가**는 서면 70점, 발표 30점이며 발표 대상은 서면 상위 두 배수입니다.',
  '',
  '| 항목 | 내용 |',
  '| --- | --- |',
  '| 지원 규모 | 과제당 최대 2억 원 |',
  '| 수행 기간 | 12개월 |',
].join('\n')

/** 1×1 PNG for a previewed picture. */
const TINY_PNG = 'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8DwHwAFBQIAX8jx0gAAAABJRU5ErkJggg=='

const user = {
  id: 'fixture-user', email: 'fixture@example.test', name: 'UI 검증', role: 'user', status: 'active',
  monthlyCredits: 1000, creditsUsed: 0, avatarColor: '#168267', allowedModels: [], createdAt: at,
  preferences: { autoMemory: false, showUsage: false, streamResponses: true },
}

function model(id: string, label: string, kinds: string[], extra: Record<string, unknown> = {}) {
  return {
    id, label, name: label, vendor: 'Fixture', provider: 'fixture', kinds, modality: 'chat',
    dataBoundary: 'external', strictLocal: false, privacyOnly: false, creditCost: 1, inputCreditCost: 1,
    supportsTools: true, supportsVision: false, contextWindow: 64000, ...extra,
  }
}

function skill(id: string, name: string) {
  return {
    id, name, slug: id, description: `${name} 절차입니다.`, whenToUse: '', body: `# ${name}`, catalogKey: null,
    source: 'personal', kinds: ['chat', 'report', 'slides'], requiredTools: [], estimatedTokens: 120,
    version: '1', enabled: true, visibility: 'private', installs: 0, originId: null, updatedAt: at, scripts: [],
  }
}

function agent(id: string, name: string) {
  return {
    ownerId: user.id, ownerName: 'Fixture', id, name, slug: id.slice(0, 8), description: `${name} 에이전트입니다.`,
    model: '', systemPrompt: '', tools: null, skillIds: null, kinds: ['chat', 'report', 'slides'], surface: null,
    renderTemplateId: null, docFormat: null, designSystemId: null, guide: '', starters: [], shareMode: 'open',
    sealed: false, temperature: 0.5, color: '#168267', enabled: true, visibility: 'private', installs: 0,
    catalogKey: null, originId: null, official: false, installed: false, runs: 0, hasKnowledge: false, updatedAt: at,
  }
}

/** An agent as `/agents` lists it, for a test that needs more than the fixture's own. */
export function fixtureAgent(id: string, name: string, extra: Record<string, unknown> = {}) {
  return { ...agent(id, name), ...extra }
}

const skillNames = ['초안 검토', '데이터 분석', '번역 검수']
const agentNames = ['논문 리뷰어', '예산 검토']
/** An agent that writes reports only: not offered on the chat screen's 「@」. */
const reportAgent = { ...agent('a9'.padEnd(33, '9'), '회의록 정리'), kinds: ['report'], surface: 'report' }

const templates = [
  { id: 'tpl-report', kind: 'document', surface: 'report', name: '비교 보고서', nameEn: 'Comparison report',
    category: '보고', categoryEn: 'Report', description: '두 안을 기준별로 비교합니다.',
    descriptionEn: 'Compares two options.', fills: [], fillsEn: [], checks: [], hasPreview: false, slideCount: 0 },
  { id: 'tpl-deck', kind: 'deck', surface: 'slides', name: '사업 소개', nameEn: 'Pitch', category: '발표',
    categoryEn: 'Talk', description: '사업을 10장으로 소개합니다.', descriptionEn: 'Ten slides.', fills: [],
    fillsEn: [], checks: [], hasPreview: false, slideCount: 0 },
]

const connector = {
  id: 'conn-1', name: 'GitHub', slug: 'github', description: '저장소 이슈를 읽습니다.', category: '개발',
  transport: 'http', endpoint: 'https://example.test/mcp', auth: 'none', kinds: [], official: true,
  installed: true, enabled: true, status: 'connected', tools: [], lastSyncAt: at, error: null,
}

function sessionRow(id: string, kind: string, messages: Record<string, unknown>[] = []) {
  return {
    id, kind, title: kind === 'chat' ? '지원 사업 공고 정리' : '새 대화', model: 'fixture/model',
    projectId: null, agentId: null, artifactId: null, pending: null, skillIds: [],
    renderTemplateId: null, pinned: false, messageCount: messages.length, createdAt: at, updatedAt: at,
    messages, preview: null, made: null,
  }
}

type SentTurn = { path: string; body: Record<string, unknown> }

/**
 * A turn's answer: stream events, or a refusal before the turn is written (`status` + `json`).
 * The fixture stores what the server would, so the transcript read after the stream matches.
 */
export type TurnReply = { events: Record<string, unknown>[] } | { status: number; json: unknown }

export async function composerFixture(
  page: Page,
  testInfo: TestInfo,
  {
    skills = true,
    agents = true,
    connectors = true,
    extraAgents = [],
    files = [],
    kinds = ['chat', 'report', 'slides', 'image', 'av'],
    reply = answer,
    turn,
  }: {
    skills?: boolean
    agents?: boolean
    connectors?: boolean
    extraAgents?: Record<string, unknown>[]
    /** The account's file box (`GET /files`); `DELETE /files/:id` takes one out. */
    files?: Record<string, unknown>[]
    /** Enabled surfaces (`/auth/config`), read on every request: a test may change them mid-way. */
    kinds?: string[]
    /** The stored answer in the fixture conversation. */
    reply?: string
    /** Answers each `POST /sessions/:id/messages`; without it every turn gets 「확인했습니다.」. */
    turn?: (body: Record<string, unknown>, sends: number) => TurnReply
  } = {},
) {
  const origin = new URL(String(testInfo.project.use.baseURL)).origin
  const unexpected: string[] = []
  const sends: SentTurn[] = []
  /** Pictures asked for (`POST /sessions/:id/images`). */
  const pictures: SentTurn[] = []
  const created: Record<string, unknown>[] = []
  /** Deletes the app sent, as 「METHOD /path?query」. */
  const deletes: string[] = []
  const box = [...files]
  page.on('pageerror', (error) => unexpected.push(`pageerror: ${error.message}`))
  const rows = new Map<string, Record<string, unknown>>()
  rows.set(chatId, sessionRow(chatId, 'chat', [
    { id: 'm0000000000000000000000000000001', role: 'user', content: question, attachments: [], createdAt: at },
    { id: 'm0000000000000000000000000000002', role: 'assistant', content: reply, attachments: [],
      model: 'fixture/model', createdAt: at },
  ]))
  let next = 2

  await page.context().routeWebSocket('**/*', (socket) => socket.close())
  await page.context().route('**/*', async (route) => {
    const request = route.request()
    const url = new URL(request.url())
    if (url.origin !== origin) return route.abort('blockedbyclient')
    if (!url.pathname.startsWith('/api/')) return route.continue()
    const path = url.pathname.slice(4)
    const method = request.method()
    const json = (value: unknown, status = 200) => route.fulfill({ status, json: value })
    const body = (() => {
      try {
        return (request.postDataJSON() ?? {}) as Record<string, unknown>
      } catch {
        return {}
      }
    })()

    if (path === '/auth/refresh') return json({ accessToken: 'fixture-only', expiresIn: 3600, user })
    if (method === 'GET' && path === '/auth/me') return json(user)
    if (method === 'GET' && path === '/auth/config') return json({
      brand: { name: 'KloudChat', logo: '' }, enabledKinds: [...kinds],
      privacy: { externalDataGuard: false }, passwordResetEnabled: false, dictationEnabled: false,
    })
    if (method === 'GET' && path === '/models') return json({
      litellmAvailable: true, defaultChatModel: 'fixture/model',
      defaults: { chat: 'fixture/model', report: 'fixture/model', slides: 'fixture/model', image: 'fixture/image' },
      defaultModelByKind: { report: 'fixture/model', slides: 'fixture/model', image: 'fixture/image' },
      models: [
        model('fixture/model', '검증 모델', ['chat', 'report', 'slides']),
        model('fixture/local', '로컬 모델', ['chat'], { strictLocal: true, dataBoundary: 'strict_local' }),
        model('fixture/image', '그림 모델', ['image'], { modality: 'image', creditPerImage: 4, supportsTools: false }),
      ],
    })
    if (method === 'GET' && path === '/credits') return json({ monthlyCredits: 1000, creditsUsed: 0, creditsRemaining: 1000 })
    if (method === 'GET' && path === '/skills') return json(skills
      ? skillNames.map((name, i) => skill(`k${String(i + 1).repeat(32)}`, name)) : [])
    if (method === 'GET' && path === '/agents') return json(agents
      ? [...agentNames.map((name, i) => agent(`a${String(i + 1).repeat(32)}`, name)), reportAgent, ...extraAgents]
      : [])
    if (method === 'GET' && path === '/connectors') return json(connectors ? [connector] : [])
    if (method === 'GET' && path === '/design-templates') return json(templates)
    // The list carries no transcripts, as the server's does not.
    if (method === 'GET' && path === '/sessions') return json([...rows.values()].map((row) => ({ ...row, messages: null })))
    if (method === 'GET' && path === '/artifacts/counts') return json({ counts: {}, total: 0 })
    if (method === 'POST' && path === '/sessions') {
      // An unsent conversation is created under the id it was opened with.
      const id = typeof body.id === 'string' ? body.id : `c${String(next++).padStart(31, '0')}`
      const row = sessionRow(id, String(body.kind ?? 'chat'))
      Object.assign(row, body.agentId ? { agentId: body.agentId } : {})
      rows.set(id, row)
      created.push(body)
      return json(row)
    }
    const sessionMatch = path.match(/^\/sessions\/([^/]+)$/)
    if (sessionMatch && method === 'GET') {
      const row = rows.get(sessionMatch[1])
      return row ? json(row) : json({ detail: 'not_found' }, 404)
    }
    if (sessionMatch && method === 'PATCH') {
      const row = rows.get(sessionMatch[1])
      if (!row) return json({ detail: 'not_found' }, 404)
      Object.assign(row, body)
      return json(row)
    }
    const sendMatch = path.match(/^\/sessions\/([^/]+)\/messages$/)
    if (sendMatch && method === 'GET') return json((rows.get(sendMatch[1])?.messages as unknown[]) ?? [])
    if (sendMatch && method === 'POST' && turn) {
      sends.push({ path, body })
      const answered = turn(body, sends.length)
      if (!('events' in answered)) return json(answered.json, answered.status)
      const row = rows.get(sendMatch[1])
      const messages = ((row?.messages as Record<string, unknown>[] | undefined) ?? []).slice()
      const stamp = () => `m${String(next++).padStart(31, '0')}`
      // A retry answers the same question again: the old answer goes, the question stays.
      const retried = messages.findIndex((m) => m.id === body.retryOf)
      if (retried >= 0) messages.splice(retried + 1)
      else messages.push({ id: stamp(), role: 'user', content: body.content, attachments: [], createdAt: at })
      const text = answered.events.filter((e) => e.type === 'delta').map((e) => String(e.text)).join('')
      const failed = answered.events.some((e) => e.type === 'error')
      if (text) {
        messages.push({ id: stamp(), role: 'assistant', content: text, attachments: [], model: 'fixture/model',
          createdAt: at, ...(failed ? { failure: 'interrupted' } : {}) })
      } else if (failed) {
        messages[messages.length - 1] = { ...messages[messages.length - 1], failure: 'no_answer' }
      }
      if (row) Object.assign(row, { messages, messageCount: messages.length })
      return route.fulfill({ contentType: 'text/event-stream',
        body: answered.events.map((event) => `data: ${JSON.stringify(event)}\n\n`).join('') })
    }
    if (sendMatch && method === 'POST') {
      sends.push({ path, body })
      return route.fulfill({ contentType: 'text/event-stream', body: [
        { type: 'delta', text: '확인했습니다.' },
        { type: 'usage', inputTokens: 4, outputTokens: 4, credits: 0 }, { type: 'done' },
      ].map((event) => `data: ${JSON.stringify(event)}\n\n`).join('') })
    }
    const pictureMatch = path.match(/^\/sessions\/([^/]+)\/images$/)
    if (pictureMatch && method === 'POST') {
      pictures.push({ path, body })
      const row = rows.get(pictureMatch[1])
      const stamp = () => `m${String(next++).padStart(31, '0')}`
      const failed = String(body.prompt).includes('실패')
      const made = { id: `p${String(next++).padStart(31, '0')}`, kind: 'image', title: body.prompt, version: 1,
        sessionId: pictureMatch[1], projectId: null, createdAt: at, updatedAt: at,
        data: { kind: 'image', prompt: body.prompt, aspect: '1:1', width: 64, height: 64, style: '자동',
          model: 'fixture/image', src: `data:image/png;base64,${TINY_PNG}` } }
      const routing = { media: 'image' }
      if (row) {
        const messages = [...((row.messages as unknown[] | undefined) ?? []),
          { id: stamp(), role: 'user', content: body.prompt, routing, createdAt: at, ...(failed ? { failure: 'no_answer' } : {}) },
          ...(failed ? [] : [{ id: stamp(), role: 'assistant', content: '', artifactIds: [made.id], routing,
            model: 'fixture/image', usage: { credits: 4 }, createdAt: at }])]
        Object.assign(row, { messages, messageCount: messages.length })
      }
      return failed ? json({ detail: 'image_failed' }, 502) : json([made])
    }
    if (method === 'GET' && path === '/files/page') {
      // The file box: origin, name search and a page at a time, as the server answers them.
      const q = (url.searchParams.get('q') ?? '').toLowerCase()
      const origin = url.searchParams.get('origin')
      const limit = Number(url.searchParams.get('limit') ?? 50)
      const start = Number(url.searchParams.get('offset') ?? url.searchParams.get('cursor') ?? 0)
      const named = box.filter((row) => !row.agentId && (!q || String(row.name).toLowerCase().includes(q)))
      const originOf = (row: Record<string, unknown>) => (row.origin === 'generated' ? 'generated' : 'upload')
      const all = named.filter((row) => !origin || originOf(row) === origin)
      // a column and its direction, ties by id; asked for none, the box's own order (newest first)
      const sort = url.searchParams.get('sort') ?? 'created'
      const down = (url.searchParams.get('dir') ?? 'desc') === 'desc'
      const value = (row: Record<string, unknown>) =>
        sort === 'name' ? String(row.name) : sort === 'size' ? Number(row.size) : String(row.createdAt)
      if (url.searchParams.has('sort') || url.searchParams.has('dir')) all.sort((a, b) => {
        const [x, y] = [value(a), value(b)]
        const by = x < y ? -1 : x > y ? 1 : String(a.id).localeCompare(String(b.id))
        return down ? -by : by
      })
      const items = all.slice(start, start + limit)
      return json({
        items, total: all.length, next: start + limit < all.length ? String(start + limit) : null,
        counts: { upload: named.filter((row) => originOf(row) === 'upload').length, generated: named.filter((row) => originOf(row) === 'generated').length },
      })
    }
    if (method === 'GET' && path === '/files') {
      const sessionId = url.searchParams.get('session_id')
      return json(sessionId ? box.filter((row) => row.sessionId === sessionId) : box)
    }
    // preview: a picture's bytes, any other file's extracted text (the row's `preview`)
    const previewMatch = path.match(/^\/files\/([^/]+)\/(content|text)$/)
    const previewed = previewMatch && method === 'GET' && box.find((row) => row.id === previewMatch[1])
    if (previewed && previewMatch[2] === 'content') {
      return route.fulfill({ contentType: String(previewed.mime), body: Buffer.from(TINY_PNG, 'base64') })
    }
    if (previewed) return json({ text: previewed.preview ?? '', truncated: false })
    const fileMatch = path.match(/^\/files\/([^/]+)$/)
    if (fileMatch && method === 'DELETE') {
      deletes.push(`DELETE ${path}`)
      const at = box.findIndex((row) => row.id === fileMatch[1])
      if (at >= 0) box.splice(at, 1)
      return route.fulfill({ status: 204, body: '' })
    }
    if (sessionMatch && method === 'DELETE') {
      deletes.push(`DELETE ${path}${url.search}`)
      rows.delete(sessionMatch[1])
      return route.fulfill({ status: 204, body: '' })
    }
    if (method === 'POST' && path === '/files') {
      return json({ id: `f${String(next++).padStart(31, '0')}`, name: 'notes.txt', size: 12, mime: 'text/plain',
        tokens: 4, projectId: null, sessionId: null, preview: '', error: null, createdAt: at }, 201)
    }
    if (method === 'POST' && /^\/artifacts\/[0-9a-z]+\/as-file$/.test(path)) {
      // a web document opened in the panel turns into its file; the fixture has none to give
      return json({ detail: 'unavailable' }, 503)
    }
    const shell = shellRead(method, path)
    if (shell) return route.fulfill(shell)
    if (method === 'GET' && (path.endsWith('/jobs') || [
      '/projects', '/artifacts', '/memory', '/tools', '/connectors/store', '/designs', '/shares',
      '/skills/store', '/user-pipelines', '/jobs',
    ].includes(path))) return json([])
    unexpected.push(`${method} ${path}`)
    return json({ detail: 'Unmocked fixture request' }, 501)
  })
  return { unexpected, sends, pictures, created, deletes }
}
