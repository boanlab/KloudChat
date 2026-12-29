import {
  ArrowLeft,
  ArrowUp,
  Ban,
  Bot,
  ChevronDown,
  Eye,
  Loader2,
  Menu,
  MessageSquarePlus,
  PauseCircle,
  Send,
  Square,
  ThumbsDown,
  ThumbsUp,
  Trash2,
  LogIn,
} from 'lucide-react'
import { useCallback, useEffect, useRef, useState, type KeyboardEvent } from 'react'
import { Link, useParams } from 'react-router-dom'
import { Markdown } from '@/components/chat/Markdown'
import { Button, ConfirmDialog, Sentences, Textarea } from '@/components/ui'
import {
  ApiError,
  StreamStalledError,
  botsApi,
  streamBot,
  type BotConversationRow,
  type BotPage as BotPageData,
  type BotTranscriptMessage,
} from '@/lib/api'
import { botErrorMessage, consentLine, noticeLines, PAUSE_LABEL, previewReason, SHARED_AGENTS_PATH } from '@/lib/publishing'
import { useT } from '@/lib/useT'
import { cn } from '@/lib/utils'
import { useStore } from '@/store/useStore'
import type { Step } from '@/types'
import { isImeKey } from '@/lib/ime'
import { usePageTitle } from '@/lib/pageTitle'

interface Turn extends BotTranscriptMessage {
  live?: boolean
  error?: string
}

/** A reply this page is still waiting for: its question and answer so far, and how to stop it. */
interface Reply {
  controller: AbortController | null
  question: Turn
  answer: Turn
}

/** 「내 대화」 comes this many at a time. */
const LIST_PAGE = 50
/** After a dropped stream: how often, and how many times, the stored conversation is read. */
const FOLLOW_MS = 3000
const FOLLOW_TRIES = 100

const wait = (ms: number) => new Promise((done) => setTimeout(done, ms))

/** noindex unless listed for everyone. */
function useNoIndex(on: boolean) {
  useEffect(() => {
    if (!on) return
    const meta = document.createElement('meta')
    meta.name = 'robots'
    meta.content = 'noindex, nofollow'
    document.head.appendChild(meta)
    return () => meta.remove()
  }, [on])
}

/** A published bot: notice, then questions to its fixed version; `embedded` frames it on an approved site without an account. */
export function BotPage({ onSignIn, embedded = false }: { onSignIn?: () => void; embedded?: boolean }) {
  const t = useT()
  const { slug = '' } = useParams()
  const signedIn = useStore((s) => s.authenticated)
  const authenticated = signedIn && !embedded
  const [bot, setBot] = useState<BotPageData | null>(null)
  usePageTitle(bot?.title)
  const [missing, setMissing] = useState(false)
  const [rows, setRows] = useState<BotConversationRow[]>([])
  const [listFailed, setListFailed] = useState(false)
  const [hasMore, setHasMore] = useState(false)
  const [current, setCurrent] = useState<BotConversationRow | null>(null)
  const [turns, setTurns] = useState<Turn[]>([])
  const [text, setText] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [listOpen, setListOpen] = useState(false)
  const [offerShare, setOfferShare] = useState(false)
  const [deleting, setDeleting] = useState(false)
  const [detail, setDetail] = useState(false)
  const seq = useRef(0)
  // id of the conversation on screen (or a key for an unstarted one); late replies go to their own conversation
  const shown = useRef('new-0')
  const running = useRef(new Map<string, Reply>())
  // How many rows 「더 보기」 opened, kept when the list reloads.
  const wanted = useRef(LIST_PAGE)
  const alive = useRef(true)
  const end = useRef<HTMLDivElement>(null)
  const input = useRef<HTMLTextAreaElement>(null)
  const focusOnConsent = useRef(false)

  useEffect(() => {
    alive.current = true
    return () => {
      alive.current = false
    }
  }, [])

  const loadList = useCallback(async () => {
    try {
      let got = await botsApi.conversations(slug)
      let last = got.length
      while (last === LIST_PAGE && got.length < wanted.current) {
        const next = await botsApi.conversations(slug, got.length)
        last = next.length
        got = [...got, ...next.filter((row) => !got.some((have) => have.id === row.id))]
      }
      setRows(got)
      setHasMore(last === LIST_PAGE)
      setListFailed(false)
    } catch {
      // The page still works; the list says it did not load instead of looking empty.
      setListFailed(true)
    }
  }, [slug])

  useEffect(() => {
    let live = true
    botsApi
      .page(slug)
      .then((page) => {
        if (!live) return
        setBot(page)
        setMissing(false)
      })
      .catch((err) => live && (err instanceof ApiError && err.status === 404 ? setMissing(true) : setError(t('챗봇을 불러오지 못했습니다. 잠시 뒤 다시 시도하세요.'))))
    void loadList()
    return () => {
      live = false
    }
    // Signing in here reopens it as a member.
  }, [slug, loadList, t, authenticated])

  useNoIndex(bot?.visibility !== 'external')

  // focus the box once enabled
  const consented = bot?.consented ?? false
  useEffect(() => {
    if (consented && focusOnConsent.current) {
      focusOnConsent.current = false
      input.current?.focus()
    }
  }, [consented])

  useEffect(() => {
    end.current?.scrollIntoView?.({ block: 'end' })
  }, [turns])

  const loadMore = async () => {
    try {
      const next = await botsApi.conversations(slug, rows.length)
      wanted.current = rows.length + LIST_PAGE
      setRows((all) => [...all, ...next.filter((row) => !all.some((have) => have.id === row.id))])
      setHasMore(next.length === LIST_PAGE)
    } catch {
      setListFailed(true)
    }
  }

  const open = async (row: BotConversationRow) => {
    setListOpen(false)
    setError(null)
    setOfferShare(false)
    shown.current = row.id
    setBusy(running.current.has(row.id))
    try {
      const got = await botsApi.conversation(slug, row.id)
      if (shown.current !== row.id) return
      setCurrent({ id: got.id, title: got.title, sharedAt: got.sharedAt, updatedAt: row.updatedAt })
      // A reply still coming: its question and the answer so far, in place of the stored question.
      const reply = running.current.get(row.id)
      const asked = reply && got.messages.at(-1)?.role === 'user'
      const stored = asked ? got.messages.slice(0, -1) : got.messages
      setTurns(reply ? [...stored, reply.question, reply.answer] : stored)
    } catch {
      if (shown.current === row.id) setError(t('대화를 불러오지 못했습니다. 잠시 뒤 다시 시도하세요.'))
    }
  }

  const fresh = () => {
    seq.current += 1
    shown.current = `new-${seq.current}`
    setBusy(false)
    setCurrent(null)
    setTurns([])
    setError(null)
    setOfferShare(false)
    setListOpen(false)
  }

  const consent = async () => {
    if (!bot) return
    try {
      await botsApi.consent(slug, bot.consentVersion)
      focusOnConsent.current = true
      // read and agreed: a phone needs the room for the answer
      setDetail(false)
      setBot({ ...bot, consented: true })
    } catch (err) {
      setError(botErrorMessage(err, t))
    }
  }

  const ask = async (question: string) => {
    if (!bot || busy || !question.trim()) return
    if (question.length > bot.maxInputChars) {
      setError(t.n('질문이 너무 깁니다. {n}자 이내로 줄이세요.', bot.maxInputChars))
      return
    }
    setError(null)
    setOfferShare(false)
    setBusy(true)
    setText('')
    let key = shown.current
    const mine = () => shown.current === key
    let conversation = current
    let made = false
    let dropped = false
    const asked = turns.filter((turn) => turn.role === 'user').length
    const now = new Date().toISOString()
    seq.current += 1
    const answerId = `pending-${seq.current}`
    const questionId = `q-${seq.current}`
    const base = { rating: null, createdAt: now }
    const asking: Turn = { ...base, id: questionId, role: 'user', content: question }
    const empty: Turn = { ...base, id: answerId, role: 'assistant', content: '', live: true }
    // Kept by conversation, so returning to it shows the answer so far.
    running.current.set(key, { controller: null, question: asking, answer: empty })
    const patch = (change: Partial<Reply>) => {
      const reply = running.current.get(key)
      if (reply) running.current.set(key, { ...reply, ...change })
    }
    setTurns((all) => [...all, asking, empty])
    const update = (fn: (turn: Turn) => Turn) => {
      const reply = running.current.get(key)
      if (!reply) return
      const next = fn(reply.answer)
      patch({ answer: next })
      if (mine()) setTurns((all) => all.map((turn) => (turn.id === reply.answer.id ? next : turn)))
    }
    // The question back in the box, as if never sent.
    const giveBack = (message: string) => {
      if (!mine()) return
      setError(message)
      setTurns((all) => all.filter((turn) => turn.id !== answerId && turn.id !== questionId))
      setText(question)
    }
    try {
      if (!conversation) {
        conversation = await botsApi.start(slug)
        made = true
        const reply = running.current.get(key)
        running.current.delete(key)
        if (mine()) {
          shown.current = conversation.id
          setCurrent(conversation)
        }
        key = conversation.id
        if (reply) running.current.set(key, reply)
      }
      const controller = new AbortController()
      patch({ controller })
      for await (const event of streamBot(slug, conversation.id, question, controller.signal)) {
        if (event.type === 'delta') update((turn) => ({ ...turn, content: turn.content + event.text }))
        else if (event.type === 'retract') update((turn) => ({ ...turn, content: turn.content.replace(event.text, '') }))
        else if (event.type === 'step') {
          const step = event as unknown as Step
          update((turn) => {
            const steps = [...(turn.steps ?? [])]
            const at = steps.findIndex((s) => s.id === step.id)
            if (at >= 0) steps[at] = { ...steps[at], ...step }
            else steps.push(step)
            return { ...turn, steps }
          })
        } else if (event.type === 'title') {
          const title = event.title
          if (mine()) setCurrent((c) => (c ? { ...c, title } : c))
        } else if (event.type === 'error') {
          update((turn) => ({ ...turn, error: event.message || t('답변을 받지 못했습니다. 다시 시도하세요.') }))
        } else if (event.type === 'done') {
          const id = event.messageId
          update((turn) => ({ ...turn, live: false, ...(id ? { id } : {}) }))
        }
      }
    } catch (err) {
      const aborted = err instanceof DOMException && err.name === 'AbortError'
      if (!aborted && conversation && (!(err instanceof ApiError) || err instanceof StreamStalledError)) {
        // The connection dropped, not a refusal: the server may still be answering.
        dropped = true
        if (mine()) setError(t('연결이 끊겼습니다. 답변을 다시 불러오는 중입니다…'))
      } else if (!aborted) {
        if (err instanceof ApiError && err.detail === 'consent_required') setBot({ ...bot, consented: false })
        if (err instanceof ApiError && err.detail === 'bot_paused') setBot({ ...bot, status: 'paused' })
        if (err instanceof ApiError && err.detail === 'visitor_blocked') setBot({ ...bot, blocked: true })
        // Failed question goes back in the box.
        giveBack(botErrorMessage(err, t, bot.maxInputChars))
        if (made) {
          // A refused first question leaves no conversation behind (the server drops it too).
          conversation = null
          running.current.delete(key)
          if (mine()) {
            seq.current += 1
            shown.current = key = `new-${seq.current}`
            setCurrent(null)
          }
        }
      }
    }
    patch({ controller: null })
    let stored: Awaited<ReturnType<typeof botsApi.conversation>> | null = null
    if (dropped && conversation) {
      // Follow the stored conversation until the answer is in.
      const id = conversation.id
      for (let n = 0; n < FOLLOW_TRIES && alive.current; n += 1) {
        await wait(n === 0 ? 1000 : FOLLOW_MS)
        try {
          const got = await botsApi.conversation(slug, id)
          if (got.messages.filter((m) => m.role === 'user').length <= asked) break
          stored = got
          if (got.messages.at(-1)?.role === 'assistant') break
        } catch (err) {
          if (err instanceof ApiError && err.status === 404) break
        }
      }
      if (!stored) giveBack(t('연결이 끊겨 질문을 보내지 못했습니다. 다시 보내세요.'))
      else if (mine()) {
        const answered = stored.messages.at(-1)?.role === 'assistant'
        setError(answered ? null : t('아직 답변이 도착하지 않았습니다. 잠시 뒤 이 대화를 다시 여세요.'))
      }
    } else if (conversation) {
      // Stored turn: id for 👍👎, words as kept.
      try {
        stored = await botsApi.conversation(slug, conversation.id)
      } catch {
        /* the streamed text stays */
      }
    }
    update((turn) => ({ ...turn, live: false }))
    running.current.delete(key)
    if (mine()) {
      setBusy(false)
      if (stored) {
        const got = stored
        setTurns(got.messages)
        setCurrent((c) => (c ? { ...c, title: got.title, sharedAt: got.sharedAt } : c))
      }
    }
    // After storing, so a first conversation appears in 「내 대화」 titled.
    void loadList()
  }

  const stop = async () => {
    const reply = running.current.get(shown.current)
    reply?.controller?.abort()
    if (!current) return
    try {
      await botsApi.stop(slug, current.id)
    } catch {
      setError(t('중지하지 못했습니다. 답변이 끝까지 작성될 수 있습니다.'))
    }
  }

  const rate = async (turn: Turn, rating: 'up' | 'down') => {
    const next = turn.rating === rating ? null : rating
    setTurns((all) => all.map((x) => (x.id === turn.id ? { ...x, rating: next } : x)))
    try {
      await botsApi.rate(slug, turn.id, next)
      if (next === 'down' && current && !current.sharedAt) setOfferShare(true)
    } catch {
      setTurns((all) => all.map((x) => (x.id === turn.id ? { ...x, rating: turn.rating } : x)))
    }
  }

  const share = async (on: boolean) => {
    if (!current) return
    try {
      const done = on ? await botsApi.share(slug, current.id) : await botsApi.unshare(slug, current.id)
      setCurrent({ ...current, sharedAt: done.sharedAt })
      setOfferShare(false)
      void loadList()
    } catch {
      setError(t('보내지 못했습니다. 잠시 뒤 다시 시도하세요.'))
    }
  }

  const remove = async () => {
    if (!current) return
    try {
      await botsApi.remove(slug, current.id)
    } catch {
      // The conversation stays on screen and in the list.
      setDeleting(false)
      setError(t('대화를 삭제하지 못했습니다. 잠시 뒤 다시 시도하세요.'))
      return
    }
    setDeleting(false)
    fresh()
    void loadList()
  }

  const onKey = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === 'Enter' && !e.shiftKey && !isImeKey(e)) {
      e.preventDefault()
      void ask(text)
    }
  }

  if (missing) {
    return (
      <div className="mx-auto flex min-h-dvh max-w-md flex-col justify-center px-6 text-center">
        <Bot size={22} className="mx-auto mb-3 text-faint" aria-hidden />
        <h1 className="text-lg font-semibold">{t('지금은 사용할 수 없습니다')}</h1>
        {/* The same words for an address not yet open and one that does not exist: nothing says an approval is waiting. */}
        <p className="mt-1.5 text-balance text-base text-muted">
          <Sentences text={t('아직 공유되지 않은 챗봇입니다. 링크를 보낸 사람에게 문의하세요.')} />
        </p>
        {embedded ? null : authenticated ? (
          <Link to={SHARED_AGENTS_PATH} className="mt-4 text-base text-accent hover:underline">
            {t('공유된 에이전트로')}
          </Link>
        ) : (
          <div className="mt-4 flex flex-wrap justify-center gap-3">
            {onSignIn && (
              <Button variant="primary" onClick={onSignIn}>
                <LogIn size={14} />
                {t('로그인')}
              </Button>
            )}
            <Link to="/b" className="inline-flex h-9 items-center text-base text-accent hover:underline">
              {t('챗봇 목록')}
            </Link>
          </div>
        )}
      </div>
    )
  }
  if (!bot) {
    return (
      <div role="status" className="flex min-h-dvh items-center justify-center gap-2 text-base text-faint">
        <Loader2 size={15} className="animate-spin" />
        {error ?? t('불러오는 중…')}
      </div>
    )
  }

  const paused = bot.status !== 'approved'
  const closed = paused || bot.blocked
  // Back: member → shared agents; visitor → public list if listed; link-only or framed → nowhere.
  const backTo = embedded ? null : bot.signedIn ? SHARED_AGENTS_PATH : bot.visibility === 'external' ? '/b' : null
  const prompts = bot.branding.suggestedPrompts
  // The maker looking at their own bot: the same screen a visitor gets, marked as a preview.
  const preview = bot.mine && authenticated
  const previewWhy = preview ? previewReason(bot, t) : ''
  const list = (
    <nav aria-label={t('내 대화')} className="flex h-full flex-col gap-2">
      <Button variant="secondary" onClick={fresh} className="w-full justify-start" disabled={!bot.consented}>
        <MessageSquarePlus size={15} />
        {t('새 대화')}
      </Button>
      <p className="px-1 pt-2 text-sm font-medium text-faint">{t('내 대화')}</p>
      <ul className="min-h-0 flex-1 space-y-0.5 overflow-y-auto" data-testid="bot-conversations">
        {listFailed ? (
          <li className="flex flex-wrap items-center gap-x-2 px-1 text-sm text-danger" data-testid="bot-conversations-failed">
            {t('불러오지 못했습니다. 잠시 뒤 다시 시도하세요.')}
            <button type="button" className="text-accent underline hover:no-underline" onClick={() => void loadList()}>
              {t('다시 시도')}
            </button>
          </li>
        ) : (
          rows.length === 0 && <li className="px-1 text-sm text-faint">{t('아직 대화가 없습니다.')}</li>
        )}
        {rows.map((row) => (
          <li key={row.id}>
            <button
              type="button"
              onClick={() => void open(row)}
              aria-current={current?.id === row.id ? 'true' : undefined}
              className={cn(
                'w-full truncate rounded-control px-2.5 py-1.5 text-left text-base transition-colors',
                current?.id === row.id ? 'bg-selected font-medium text-fg' : 'text-muted hover:bg-elevated hover:text-fg',
              )}
            >
              {row.title || t('새 대화')}
            </button>
          </li>
        ))}
        {hasMore && !listFailed && (
          <li>
            <button
              type="button"
              onClick={() => void loadMore()}
              className={cn(
                'w-full rounded-control px-2.5 py-1.5 text-left text-sm text-accent',
                'hover:bg-elevated',
              )}
            >
              {t('더 보기')}
            </button>
          </li>
        )}
      </ul>
      <p className="px-1 text-xs text-faint">
        {t.n('마지막 질문 후 {n}일이 지나면 대화가 삭제됩니다.', bot.retentionDays)}
      </p>
    </nav>
  )

  return (
    <div className="flex h-dvh flex-col bg-bg text-fg">
      {preview && (
        <div className="border-b border-accent/25 bg-accent-soft px-4 py-2 text-sm" data-testid="bot-preview" style={{ paddingTop: 'max(0.5rem, env(safe-area-inset-top))' }}>
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
            <span className="flex items-center gap-1.5 font-medium text-accent">
              <Eye size={14} aria-hidden />
              {t('미리보기')}
            </span>
            <span className="min-w-0 flex-1 max-sm:basis-48">{t('방문자에게 보이는 화면입니다.')}</span>
            {bot.publicationId && (
              <Link to={`/customize/publications/${bot.publicationId}`} className="text-accent hover:underline">
                {t('관리 화면으로 이동')}
              </Link>
            )}
          </div>
          {previewWhy && <p className="mt-0.5 text-muted" data-testid="bot-preview-reason">{previewWhy}</p>}
        </div>
      )}
      <header
        className="flex items-center gap-3 border-b border-line px-4 py-3"
        style={{ paddingTop: preview ? '0.75rem' : 'max(0.75rem, env(safe-area-inset-top))' }}
      >
        {backTo && (
          <Link to={backTo} className="grid size-9 place-items-center rounded-control text-muted hover:bg-elevated hover:text-fg" aria-label={t(bot.signedIn ? '공유된 에이전트로' : '챗봇 목록으로')}>
            <ArrowLeft size={17} />
          </Link>
        )}
        <span className="grid size-9 shrink-0 place-items-center rounded-control text-white" style={{ backgroundColor: bot.color }} aria-hidden>
          <Bot size={17} />
        </span>
        <div className="min-w-0 flex-1">
          <h1 className="truncate text-md font-semibold">{bot.title}</h1>
          <p className="truncate text-sm text-faint">
            {bot.ownerName ? t('만든 사람: {name}').replace('{name}', bot.ownerName) : bot.description}
            {bot.ownerName && bot.description && <span className="max-sm:hidden"> · {bot.description}</span>}
          </p>
        </div>
        <Button variant="ghost" size="icon" className="md:hidden" onClick={() => setListOpen((v) => !v)} aria-label={t('내 대화')} aria-expanded={listOpen}>
          <Menu size={17} />
        </Button>
      </header>

      <div className="flex min-h-0 flex-1">
        {/* Below md (a phone, or a laptop zoomed to 200%) the list is a drawer, not a column. */}
        <aside className="w-64 shrink-0 border-r border-line p-3 max-md:hidden">{list}</aside>
        {listOpen && (
          <div className="fixed inset-0 z-40 md:hidden" role="dialog" aria-label={t('내 대화')}>
            <div className="absolute inset-0 bg-black/40" onClick={() => setListOpen(false)} />
            <div className="absolute inset-y-0 left-0 w-72 max-w-[85vw] bg-panel p-3 shadow-float">{list}</div>
          </div>
        )}

        <main className="flex min-w-0 flex-1 flex-col">
          {current && turns.length > 0 && (
            <div className="flex flex-wrap items-center gap-2 border-b border-line px-4 py-2 text-sm">
              <span className="min-w-0 flex-1 truncate font-medium">{current.title || t('새 대화')}</span>
              {current.sharedAt ? (
                <span className="flex items-center gap-2 text-success" data-testid="bot-shared">
                  {t('만든 사람에게 보냈습니다')}
                  <button type="button" className="text-muted underline hover:text-fg" onClick={() => void share(false)}>
                    {t('보내기 취소')}
                  </button>
                </span>
              ) : (
                <Button size="sm" variant="ghost" onClick={() => void share(true)} disabled={busy}>
                  <Send size={13} />
                  {t('만든 사람에게 보내기')}
                </Button>
              )}
              <Button size="sm" variant="ghost" onClick={() => setDeleting(true)} aria-label={t('이 대화 삭제')} disabled={busy}>
                <Trash2 size={13} />
              </Button>
            </div>
          )}

          <div className="min-h-0 flex-1 overflow-y-auto px-4 py-6">
            <div className="mx-auto max-w-3xl space-y-6">
              {bot.blocked && (
                <p role="status" className="flex items-start gap-2 rounded-card border border-danger/30 bg-danger/5 px-4 py-3 text-base text-danger" data-testid="bot-blocked">
                  <Ban size={16} className="mt-0.5 shrink-0" aria-hidden />
                  {t('이 챗봇을 사용할 수 없습니다.')}
                </p>
              )}
              {paused && !bot.blocked && (
                <p role="status" className="flex items-start gap-2 rounded-card border border-warn/30 bg-warn/5 px-4 py-3 text-base text-warn" data-testid="bot-paused">
                  <PauseCircle size={16} className="mt-0.5 shrink-0" aria-hidden />
                  <span>
                    {t('지금은 이 챗봇을 사용할 수 없습니다.')}
                    {bot.mine && bot.pauseReason && ` ${t(PAUSE_LABEL[bot.pauseReason] ?? '')}`}
                  </span>
                </p>
              )}
              {turns.length === 0 ? (
                <section className="space-y-4 pt-6 text-center">
                  <p className="text-lg font-semibold">{bot.title}</p>
                  {(bot.branding.greeting || bot.description) && (
                    <p className="mx-auto max-w-xl whitespace-pre-wrap text-base text-muted">{bot.branding.greeting || bot.description}</p>
                  )}
                  {prompts.length > 0 && !closed && (
                    <div className="flex flex-wrap justify-center gap-2" data-testid="bot-prompts">
                      {prompts.map((line) => (
                        <button
                          key={line}
                          type="button"
                          disabled={!bot.consented}
                          onClick={() => void ask(line)}
                          className="max-w-full rounded-full border border-line bg-panel px-3.5 py-1.5 text-left text-sm transition-colors hover:border-accent/40 hover:bg-accent-soft disabled:cursor-not-allowed disabled:opacity-60 disabled:hover:border-line disabled:hover:bg-panel"
                        >
                          {line}
                        </button>
                      ))}
                    </div>
                  )}
                </section>
              ) : (
                turns.map((turn) =>
                  turn.role === 'user' ? (
                    <div key={turn.id} className="flex justify-end">
                      <p className="max-w-[85%] rounded-card bg-selected px-4 py-2.5 text-base whitespace-pre-wrap">{turn.content}</p>
                    </div>
                  ) : (
                    <article key={turn.id} className="space-y-2" aria-busy={turn.live || undefined}>
                      {(turn.steps?.length ?? 0) > 0 && (
                        <ul className="space-y-0.5 text-sm text-faint" data-testid="bot-steps">
                          {turn.steps!.map((step) => (
                            <li key={step.id} className="flex items-center gap-1.5">
                              {step.status === 'running' ? <Loader2 size={12} className="animate-spin" /> : <span aria-hidden>·</span>}
                              {t(step.label)}
                            </li>
                          ))}
                        </ul>
                      )}
                      {turn.content ? (
                        <Markdown>{turn.content}</Markdown>
                      ) : turn.live ? (
                        <p className="flex items-center gap-2 text-base text-faint">
                          <Loader2 size={14} className="animate-spin" />
                          {t('답변 작성 중…')}
                        </p>
                      ) : null}
                      {turn.error && <p className="text-base text-danger">{turn.error}</p>}
                      {!turn.live && turn.content && !turn.id.startsWith('pending-') && (
                        <div className="flex items-center gap-1" data-testid="bot-rating">
                          <Button
                            size="icon"
                            variant="ghost"
                            aria-label={t('도움이 됨')}
                            aria-pressed={turn.rating === 'up'}
                            onClick={() => void rate(turn, 'up')}
                            className={cn(turn.rating === 'up' && 'text-accent')}
                          >
                            <ThumbsUp size={14} />
                          </Button>
                          <Button
                            size="icon"
                            variant="ghost"
                            aria-label={t('도움이 안 됨')}
                            aria-pressed={turn.rating === 'down'}
                            onClick={() => void rate(turn, 'down')}
                            className={cn(turn.rating === 'down' && 'text-danger')}
                          >
                            <ThumbsDown size={14} />
                          </Button>
                        </div>
                      )}
                    </article>
                  ),
                )
              )}
              {offerShare && current && !current.sharedAt && (
                <div className="flex flex-wrap items-center gap-2 rounded-card border border-line bg-elevated px-4 py-3 text-base" data-testid="bot-offer-share">
                  <span className="min-w-0 flex-1 max-sm:basis-32">{t('챗봇을 만든 사람에게 이 대화를 보낼까요? 개인정보는 가려집니다.')}</span>
                  <Button size="sm" variant="primary" onClick={() => void share(true)}>
                    {t('보내기')}
                  </Button>
                  <Button size="sm" variant="ghost" onClick={() => setOfferShare(false)}>
                    {t('보내지 않기')}
                  </Button>
                </div>
              )}
              <div ref={end} />
            </div>
          </div>

          {/* A bot that cannot answer takes no question. */}
          {!closed && (
          <footer className="border-t border-line px-4 pt-3" style={{ paddingBottom: 'max(0.75rem, env(safe-area-inset-bottom))' }}>
            <div className="mx-auto max-w-3xl">
              {error && (
                <p role="alert" className="mb-2 text-base text-danger">
                  {error}
                </p>
              )}
              <div className="mb-2 text-sm text-muted" data-testid="bot-notice">
                <label className="flex items-start gap-2">
                  <input
                    type="checkbox"
                    className="mt-0.5 size-4 shrink-0 accent-[var(--accent)]"
                    checked={bot.consented}
                    disabled={bot.consented}
                    onChange={() => void consent()}
                  />
                  <span>{consentLine(bot.conversationView, bot.retentionDays, t)}</span>
                </label>
                <button
                  type="button"
                  className="ml-6 mt-0.5 inline-flex items-center gap-0.5 text-accent hover:underline"
                  aria-expanded={detail}
                  onClick={() => setDetail((v) => !v)}
                >
                  {t('자세히')}
                  <ChevronDown size={13} className={cn('transition-transform', detail && 'rotate-180')} aria-hidden />
                </button>
                {detail && (
                  <ul className="mt-1 list-disc space-y-1 pl-10 text-sm" data-testid="bot-notice-detail">
                    {noticeLines(bot.conversationView, bot.retentionDays, t, bot.signedIn).map((line) => (
                      <li key={line}>{line}</li>
                    ))}
                  </ul>
                )}
              </div>
              <div className="flex items-end gap-2">
                <Textarea
                  ref={input}
                  rows={2}
                  value={text}
                  disabled={!bot.consented || closed}
                  onChange={(e) => setText(e.target.value)}
                  onKeyDown={onKey}
                  aria-label={t('질문 입력')}
                  placeholder={
                    !bot.consented
                      ? t('위 안내의 확인란을 선택하면 질문할 수 있습니다')
                      : bot.branding.placeholder || t('질문을 입력하세요')
                  }
                  className="max-h-48 min-h-11"
                />
                {busy ? (
                  <Button variant="secondary" size="icon" className="size-11" onClick={() => void stop()} aria-label={t('중지')}>
                    <Square size={15} />
                  </Button>
                ) : (
                  <Button
                    variant="primary"
                    size="icon"
                    className="size-11"
                    disabled={!bot.consented || closed || !text.trim()}
                    onClick={() => void ask(text)}
                    aria-label={t('보내기')}
                  >
                    <ArrowUp size={17} />
                  </Button>
                )}
              </div>
              <p className="mt-1.5 flex justify-end text-xs text-faint">
                <span className={cn(text.length > bot.maxInputChars && 'text-danger')}>
                  {text.length.toLocaleString()} / {bot.maxInputChars.toLocaleString()}
                </span>
              </p>
            </div>
          </footer>
          )}
        </main>
      </div>
      <ConfirmDialog
        open={deleting}
        onClose={() => setDeleting(false)}
        onConfirm={() => void remove()}
        title={t('이 대화 삭제')}
        description={t('되돌릴 수 없습니다.')}
      />
    </div>
  )
}
