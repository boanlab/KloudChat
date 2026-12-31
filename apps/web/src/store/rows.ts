/** Server rows as the screen keeps them. */
import type {
  AgentRow,
  ArtifactRow,
  ConnectorRow,
  FileRow,
  MemoryRow,
  MessageRow,
  ProjectRow,
  SessionRow,
  SkillRow,
  StoreSkillRow,
} from '@/lib/api'
import { fileSize } from '@/lib/utils'
import type {
  Agent,
  Artifact,
  Connector,
  MediaTurn,
  MemoryEntry,
  Message,
  MessageAttachment,
  Project,
  ProjectFile,
  Session,
  SessionKind,
  Skill,
  StoreSkill,
} from '@/types'
import { goneRows, notGone } from '@/store/loads'
import { tr } from '@/store/state'
import type { State } from '@/store/state'
import { storedRun, toStep } from '@/store/steps'

function toMessage(raw: MessageRow): Message {
  return {
    id: raw.id,
    persisted: true,
    role: raw.role,
    content: raw.content || raw.variants?.find((v) => v.content)?.content || '',
    createdAt: raw.createdAt,
    model: raw.model,
    routing: raw.routing ?? undefined,
    steps: raw.steps?.map((s) => toStep(s as Record<string, unknown>)),
    run: storedRun(raw.routing),
    attachments: raw.attachments?.map((a) =>
      typeof a === 'string'
        ? { name: a, size: '', type: '' }
        : (a as MessageAttachment),
    ),
    usage: raw.usage ?? undefined,
    startedFrom: raw.startedFrom ?? undefined,
    artifactIds: raw.artifactIds ?? undefined,
    artifactVersion: raw.artifactVersion ?? undefined,
    failure: raw.failure ?? undefined,
    media: (raw.routing as { media?: MediaTurn } | null)?.media,
    liked: raw.rating ?? null,
    superseded: raw.superseded ?? undefined,
  }
}

/** Merges a listed row over the held one: the list has no transcript or chat document, so those stay. */
export function listedSession(raw: SessionRow, held: Session | undefined): Session {
  const fresh = toSession(raw, held?.messages)
  return fresh.artifactId === null && held?.artifactId ? { ...fresh, artifactId: held.artifactId } : fresh
}

export function toSession(raw: SessionRow, keepMessages?: Message[]): Session {
  return {
    id: raw.id,
    kind: raw.kind,
    title: raw.title || tr('새 작업'),
    projectId: raw.projectId,
    agentId: raw.agentId,
    pipelineId: raw.pipelineId ?? null,
    model: raw.model,
    localOnly: raw.localOnly ?? false,
    reasoningMode: raw.reasoningMode ?? null,
    artifactId: raw.artifactId,
    pending: raw.pending ?? null,
    renderTemplateId: raw.renderTemplateId ?? null,
    formFiles: raw.formFiles ?? null,
    skillIds: raw.skillIds ?? [],
    pinned: raw.pinned,
    createdAt: raw.createdAt,
    updatedAt: raw.updatedAt,
    messages: raw.messages ? raw.messages.map(toMessage) : (keepMessages ?? []),
    preview: raw.preview,
    messageCount: raw.messageCount,
    made: raw.made ?? null,
  }
}

/* ── wire row → component shape ──────────────────────────────────────── */

/** Exact for small files: an empty one reads 「0 B」, not 「1 KB」. */
const bytes = (n: number) => fileSize(n)

export function toProjectFile(f: FileRow): ProjectFile {
  return {
    id: f.id,
    name: f.name,
    size: bytes(f.size),
    type: f.mime || f.name.split('.').pop() || '',
    addedAt: f.createdAt,
    tokens: f.tokens,
    sourceUrl: f.sourceUrl,
    preview: f.preview,
    error: f.error,
    indexed: f.indexed,
    ocrState: f.ocrState,
    ocrTotal: f.ocrTotal,
    ocrDone: f.ocrDone,
    ocrReview: f.ocrReview,
    mediaState: f.mediaState,
    mediaStage: f.mediaStage,
    mediaDone: f.mediaDone,
    mediaTotal: f.mediaTotal,
    mediaDuration: f.mediaDuration,
  }
}

export function toProject(p: ProjectRow): Project {
  return {
    id: p.id,
    name: p.name,
    description: p.description,
    emoji: p.emoji,
    instructions: p.instructions,
    files: p.files.map(toProjectFile),
    sessionIds: p.sessionIds,
    skillIds: p.skillIds,
    designSystemId: p.designSystemId ?? null,
    renderTemplates: p.renderTemplates ?? {},
    formFiles: Object.fromEntries(Object.entries(p.formFiles ?? {}).filter(([, v]) => !!v)) as Project['formFiles'],
    formRows: p.formRows ?? [],
    designBrief: p.designBrief ?? '',
    strictLocalWebSearch: p.strictLocalWebSearch ?? null,
    updatedAt: p.updatedAt,
  }
}

export function toArtifact(a: ArtifactRow): Artifact {
  return {
    id: a.id,
    title: a.title,
    version: a.version,
    createdAt: a.createdAt,
    updatedAt: a.updatedAt,
    sessionId: a.sessionId,
    projectId: a.projectId,
    kind: a.kind,
    // `data` holds the kind-specific body, which the union carries at the top level.
    ...(a.data ?? {}),
    // After the spread, so a body carrying the key cannot decide it.
    partial: a.partial === true,
    ...(a.section ? { section: a.section } : {}),
  } as Artifact
}

/** Listing cards laid over held full copies: a full body wins while its version matches. */
/** The page of artifacts plus the held rows a screen still needs: the open document and the open
 *  conversation's own. In front, so the last row stays the page's (the cursor of the next one). */
export function withShown(page: Artifact[], s: State): Artifact[] {
  const listed = new Set(page.map((a) => a.id))
  const shown = s.sessions.find((c) => c.id === s.activeSessionId)
  const named = new Set(shown?.messages.flatMap((m) => m.artifactIds ?? []) ?? [])
  const kept = s.artifacts.filter((a) => !listed.has(a.id) && !goneRows.has(a.id) &&
    (a.id === s.openArtifactId || (shown && (a.sessionId === shown.id || a.id === shown.artifactId || named.has(a.id)))))
  return [...kept, ...page]
}

/** A project as the server has it, less the files deleted here inside their undo window. */
export function shownProject(row: ProjectRow): Project {
  const project = toProject(row)
  return { ...project, files: notGone(project.files) }
}

export function mergeArtifacts(incoming: Artifact[], held: Artifact[]): Artifact[] {
  const byId = new Map(held.map((a) => [a.id, a]))
  return incoming.map((row) => {
    const mine = byId.get(row.id)
    if (!row.partial || !mine || mine.partial) return row
    return {
      ...mine,
      title: row.title,
      version: row.version,
      updatedAt: row.updatedAt,
      sessionId: row.sessionId,
      projectId: row.projectId,
      partial: mine.version !== row.version,
    } as Artifact
  })
}

export function toSkill(s: SkillRow): Skill {
  return {
    id: s.id,
    name: s.name,
    slug: s.slug,
    description: s.description,
    whenToUse: s.whenToUse,
    body: s.body ?? '',
    catalogKey: s.catalogKey ?? null,
    requiredTools: s.requiredTools ?? [],
    estimatedTokens: s.estimatedTokens ?? 0,
    source: (s.source as Skill['source']) ?? 'personal',
    kinds: (s.kinds ?? []) as SessionKind[],
    enabled: s.enabled,
    visibility: (s.visibility as Skill['visibility']) ?? 'private',
    installs: s.installs ?? 0,
    originId: s.originId ?? null,
    originOwnerName: s.originOwnerName ?? '',
    originOfficial: s.originOfficial ?? false,
    edited: s.edited ?? false,
    version: s.version,
    updatedAt: s.updatedAt,
    scripts: s.scripts ?? [],
    server: s.server,
    scriptFiles: s.scriptFiles ?? [],
    review: s.review ?? '',
    reviewNote: s.reviewNote ?? '',
    listed: s.listed !== false,
  }
}

export function toStoreSkill(s: StoreSkillRow): StoreSkill {
  return {
    ...toSkill(s),
    ownerId: s.ownerId,
    ownerName: s.ownerName,
    official: s.official ?? false,
    installed: s.installed ?? false,
  }
}

export function toMemory(m: MemoryRow): MemoryEntry {
  return {
    id: m.id,
    name: m.name,
    description: m.description,
    type: m.type as MemoryEntry['type'],
    body: m.body,
    scope: m.scope,
    links: m.links,
    pinned: m.pinned,
    updatedAt: m.updatedAt,
  }
}

export function toAgent(a: AgentRow): Agent {
  return {
    ownerId: a.ownerId,
    ownerName: a.ownerName,
    id: a.id,
    name: a.name,
    slug: a.slug,
    description: a.description,
    model: a.model,
    systemPrompt: a.systemPrompt,
    tools: a.tools,
    skillIds: a.skillIds,
    activeSkillIds: a.activeSkillIds ?? [],
    kinds: a.kinds as SessionKind[],
    surface: (a.surface ?? null) as SessionKind | null,
    renderTemplateId: a.renderTemplateId ?? null,
    docFormat: a.docFormat ?? null,
    designSystemId: a.designSystemId ?? null,
    designName: a.designName ?? '',
    designBrief: a.designBrief ?? '',
    formFiles: a.formFiles ?? {},
    guide: a.guide ?? '',
    contact: a.contact ?? '',
    starters: a.starters ?? [],
    shareMode: a.shareMode ?? 'open',
    shareKnowledge: a.shareKnowledge ?? false,
    sealed: a.sealed ?? false,
    temperature: a.temperature,
    outputLanguage: a.outputLanguage ?? 'auto',
    webSearchDefault: a.webSearchDefault ?? 'auto',
    useMemory: a.useMemory ?? true,
    color: a.color,
    enabled: a.enabled,
    visibility: a.visibility as Agent['visibility'],
    installs: a.installs,
    catalogKey: a.catalogKey ?? null,
    pipelineId: a.pipelineId ?? null,
    originId: a.originId ?? null,
    official: a.official ?? false,
    installed: a.installed ?? false,
    runs: a.runs,
    hasKnowledge: a.hasKnowledge,
    withheldKnowledge: a.withheldKnowledge ?? false,
    lentKnowledge: a.lentKnowledge ?? false,
    sealedCopies: a.sealedCopies ?? 0,
    originGone: a.originGone ?? false,
    updatedAt: a.updatedAt,
    baseKey: a.baseKey ?? null,
    checkSkills: a.checkSkills ?? null,
    checkOptions: a.checkOptions ?? null,
    bundles: a.bundles ?? null,
    gapQuestions: a.gapQuestions ?? null,
    inheritedQuestions: a.inheritedQuestions ?? [],
    processSettings: a.processSettings ?? null,
    inheritedSettings: a.inheritedSettings,
    baseQuestions: a.baseQuestions ?? [],
    process: a.process ?? null,
  }
}

export function toConnector(c: ConnectorRow): Connector {
  return {
    id: c.id,
    name: c.name,
    slug: c.slug,
    description: c.description,
    category: c.category,
    transport: c.transport as Connector['transport'],
    endpoint: c.endpoint,
    auth: c.auth as Connector['auth'],
    status: c.status as Connector['status'],
    installed: c.installed,
    enabled: c.enabled,
    kinds: c.kinds as SessionKind[],
    tools: c.tools.map((t) => ({
      name: t.name,
      description: t.description,
      summary: t.summary ?? '',
      readOnly: t.readOnly,
      enabled: t.enabled,
    })),
    envKeys: c.envKeys ?? [],
    official: c.official,
    byDefault: !!c.byDefault,
    visibility: c.visibility ?? 'private',
    originId: c.originId ?? null,
    originOwnerName: c.originOwnerName ?? '',
    originGone: !!c.originGone,
    requiredEnv: c.requiredEnv ?? [],
    listed: c.listed ?? true,
    toolsKeyVar: c.toolsKeyVar ?? '',
    toolsKeyFeature: c.toolsKeyFeature ?? '',
    sharedEnv: c.sharedEnv ?? {},
    installs: c.installs ?? 0,
    icon: '🔌',
    color: '#6b7280',
    lastSyncAt: c.lastSyncAt,
    error: c.error ?? undefined,
  }
}
