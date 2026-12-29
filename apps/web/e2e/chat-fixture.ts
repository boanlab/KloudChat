import type { Page } from '@playwright/test'
import type { AnswerRunInfo, TurnReasoning } from '../src/types'

/** The chat screens answered by fixtures: models, one conversation, and a turn that answers. */

export const now = '2026-11-13T00:00:00.000Z'
export const sessionId = 'cccccccccccccccccccccccccccccccc'

export const model = (id: string, label: string, boundary: 'self_hosted' | 'hybrid' | 'external', cost = 0, reasoningControl = false) => ({
  id,
  label,
  name: label,
  vendor: 'Mock',
  provider: boundary === 'external' ? 'openrouter' : 'hosted_vllm',
  dataBoundary: boundary,
  strictLocal: boundary === 'self_hosted',
  privacyOnly: boundary === 'self_hosted',
  modality: 'chat',
  kinds: ['chat', 'report', 'slides'],
  creditCost: cost,
  inputCreditCost: cost,
  contextWindow: 128_000,
  supportsVision: false,
  supportsTools: true,
  reasoningControl,
  description: `${label} description`,
})

export const models = [
  model('local/flash', 'Mock · Flash', 'hybrid'),
  model('external/deep', 'Mock · Deep', 'external', 40),
]

export type State = {
  sessions: Record<string, unknown>[]
  /** Turns sent, as posted. */
  turns: Record<string, unknown>[]
  creates: Record<string, unknown>[]
  patches: Record<string, unknown>[]
  /** PATCH /auth/me bodies, as sent. */
  profilePatches: Record<string, unknown>[]
}

export async function mockApp(
  page: Page,
  modelByKind?: Record<string, string>,
  options: {
    reasoning?: TurnReasoning
    showUsage?: boolean
    /** One conversation is already there, at `/s/${sessionId}`. */
    opened?: boolean
    catalogue?: ReturnType<typeof model>[]
    /** What the answer says it ran on (`routing.runInfo`). */
    runInfo?: AnswerRunInfo
  } = {},
) {
  await page.route('**/api/**', (r) => r.abort('blockedbyclient'))
  const state: State = { sessions: [], turns: [], creates: [], patches: [], profilePatches: [] }
  let me: Record<string, unknown> = {}
  await page.route(/\/api\/auth\/me$/, async (r) => {
    const patch = (r.request().postDataJSON() ?? {}) as { preferences?: Record<string, unknown> }
    state.profilePatches.push(patch)
    me = { ...me, preferences: { ...(me.preferences as object), ...(patch.preferences ?? {}) } }
    await r.fulfill({ json: me })
  })
  await page.route(/\/api\/auth\/refresh$/, (r) =>
    r.fulfill({
      json: {
        accessToken: 't',
        expiresIn: 3_600,
        user: me = {
          id: 'user-1', email: 's@example.com', name: 'Admin', role: 'admin', status: 'active',
          monthlyCredits: 10_000, creditsUsed: 0, cycleResetsAt: null, avatarColor: '#64748b',
          litellmKeyPreview: null, litellmKeyIssuedAt: null,
          preferences: {
            streamResponses: true, autoMemory: false, showUsage: options.showUsage ?? false, privacyDefaultAction: 'ask',
            ...(modelByKind ? { modelByKind } : {}),
            // what this "server" stored since: a reload reads it back
            ...((me.preferences as object | undefined) ?? {}),
          },
          allowedModels: [], createdAt: now, lastActiveAt: now,
        },
      },
    }),
  )
  await page.route(/\/api\/auth\/config$/, (r) =>
    r.fulfill({
      json: {
        passwordResetEnabled: false, dictationEnabled: false, brand: { name: 'KloudChat', logo: '' },
        enabledKinds: ['chat', 'report', 'slides'], privacy: { externalDataGuard: false, allowUserRawExternal: false },
      },
    }),
  )
  await page.route(/\/api\/models$/, (r) =>
    r.fulfill({
      json: {
        models: options.catalogue ?? models,
        litellmAvailable: true,
        defaultChatModel: 'local/flash',
        autoRouting: {
          enabled: true, available: true, reason: null, classifierModelId: 'local/flash',
          economyModelIds: ['local/flash'], qualityAvailable: true, qualityReason: null,
          qualityModelIds: ['external/deep'],
        },
      },
    }),
  )
  for (const endpoint of [
    /\/api\/projects(?:\?.*)?$/, /\/api\/artifacts(?:\?.*)?$/, /\/api\/skills(?:\?.*)?$/,
    /\/api\/memory(?:\?.*)?$/, /\/api\/agents(?:\?.*)?$/, /\/api\/tools(?:\?.*)?$/,
    /\/api\/templates(?:\?.*)?$/, /\/api\/connectors(?:\?.*)?$/, /\/api\/connectors\/store(?:\?.*)?$/,
    /\/api\/files(?:\?.*)?$/,
  ]) {
    await page.route(endpoint, (r) => r.fulfill({ json: [] }))
  }
  await page.route(/\/api\/admin\/settings$/, (r) =>
    r.fulfill({
      json: {
        litellm: { baseUrl: 'http://litellm:4000', baseUrlSource: 'database', kloudllmBaseUrl: '', kloudllmBaseUrlEffective: 'http://kloudllm:8080', appKeySet: true, appKeyPreview: '1234', appKeySource: 'database' },
        smtp: { host: '', port: '', security: 'starttls', username: '', from: '', appBaseUrl: '', passwordSet: false, passwordPreview: '', hostSource: 'environment', passwordResetEnabled: false },
        status: 'ok', brand: { name: 'KloudChat', logo: '' }, enabledKinds: ['chat'],
        tools: { toolsBaseUrl: '', features: [] }, credits: { perUsd: 1_000, budgetHeadroom: 1.1 }, unpricedModels: [],
      },
    }),
  )
  const row = {
    id: sessionId, kind: 'chat', title: '대화', projectId: null, agentId: null, model: '',
    routingMode: 'manual', artifactId: null, pinned: false, createdAt: now, updatedAt: now,
    messages: [], preview: null, messageCount: 0,
  }
  await page.route(/\/api\/sessions(?:\?.*)?$/, async (r) => {
    if (r.request().method() === 'GET') {
      await r.fulfill({ json: state.sessions.map((s) => ({ ...s, messages: null })) })
      return
    }
    const payload = r.request().postDataJSON() as Record<string, unknown>
    state.creates.push(payload)
    const created = {
      ...row,
      id: (payload.id as string | undefined) ?? sessionId,
      model: payload.model ?? '',
      reasoningMode: payload.reasoningMode ?? null,
    }
    state.sessions = [created]
    await r.fulfill({ status: 201, json: created })
  })
  await page.route(/\/api\/sessions\/[a-z0-9]+$/, async (r) => {
    const current = state.sessions[0]
    if (r.request().method() === 'GET') {
      await r.fulfill({ json: current })
      return
    }
    const payload = r.request().postDataJSON() as Record<string, unknown>
    state.patches.push(payload)
    state.sessions = [{ ...current, ...payload }]
    await r.fulfill({ json: state.sessions[0] })
  })
  await page.route('**/api/sessions/*/messages', async (r) => {
    state.turns.push(r.request().postDataJSON() as Record<string, unknown>)
    const routing = {
      requestedModels: ['local/flash'],
      routedModels: ['local/flash'],
      effectiveModels: ['local/flash'],
      actualModels: ['local/flash'],
      action: 'none',
      dataBoundary: 'hybrid',
      ...(options.reasoning ? { reasoning: options.reasoning } : {}),
      ...(options.runInfo ? { runInfo: options.runInfo } : {}),
    }
    state.sessions = state.sessions.map((s) => ({
      ...s,
      messages: [
        { id: 'u1', role: 'user', content: '안녕', attachments: [], steps: null, variants: null, usage: null, model: null, routing: null, createdAt: now },
        { id: 'a1', role: 'assistant', content: '안녕하세요!', attachments: [], steps: null, variants: null, usage: { inputTokens: 3, outputTokens: 1, credits: 0 }, model: routing.actualModels[0], routing, createdAt: now },
      ],
      messageCount: 2,
    }))
    await r.fulfill({
      status: 200,
      headers: { 'content-type': 'text/event-stream', 'cache-control': 'no-cache' },
      body: [
        `data: ${JSON.stringify({ type: 'privacy_route', ...routing })}`,
        'data: {"type":"delta","text":"안녕하세요!"}',
        'data: {"type":"usage","inputTokens":3,"outputTokens":1,"credits":0}',
        'data: {"type":"done"}',
        '',
      ].join('\n'),
    })
  })
  if (options.opened) state.sessions = [row]
  return state
}

