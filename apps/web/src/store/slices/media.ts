import { ApiError, errorMessage, sessionsApi } from '@/lib/api'
import { servedAspect } from '@/lib/aspects'
import { mediaFailure } from '@/lib/failures'
import { FIGURE_STYLES, modelDrawsFigure } from '@/lib/figureRoute'
import { imageModelId } from '@/lib/imageEdit'
import { voiceFor } from '@/lib/voices'
import { beginRun, endRun } from '@/store/conversations'
import { drawFigure } from '@/store/figures'
import { beginMediaTurn, failMediaTurn, finishMediaTurn } from '@/store/mediaTurns'
import { pickedModel } from '@/store/models'
import { toArtifact } from '@/store/rows'
import { tr } from '@/store/state'
import type { State, StoreGet, StoreSet } from '@/store/state'

export const mediaSlice = (set: StoreSet, get: StoreGet) => ({
  mediaError: null,
  retryMediaTurn: async (sessionId, prompt, media) => {
    const kind = media ?? get().sessions.find((c) => c.id === sessionId)?.kind
    if (kind === 'image_edit') {
      const source = get().imageEdit
      if (source?.sessionId === sessionId) return get().editImage(sessionId, prompt, source)
      // The picture is not held after a reload: a fresh drawing would not be the edit asked for.
      set({ notice: tr('수정할 이미지를 다시 선택하세요. 이미지 아래의 「이미지 수정」을 누르면 됩니다.') })
    } else if (kind === 'image') await get().generateImages(sessionId, prompt)
    else if (kind === 'av') await get().generateAudio(sessionId, prompt)
  },
  generateAudio: async (sessionId, prompt, opts = {}) => {
    const { avOptions } = get()
    const fresh = sessionId ? null : await get().newSession(opts.startIn ?? 'av', { projectId: opts.projectId ?? null })
    let id: string
    try {
      id = await get().ensureSession(sessionId ?? fresh!)
    } catch (err) {
      if (fresh) void get().deleteSession(fresh)
      set({ mediaError: errorMessage(err, tr('오디오를 만들지 못했습니다. 잠시 뒤 다시 시도하세요.')) })
      return
    }
    if (fresh) opts.onSession?.(id)
    const { promptId, answerId } = beginMediaTurn(set, id, prompt, 'av')
    beginRun(set, id)
    try {
      const row = await sessionsApi.audio(id, {
        prompt,
        model: pickedModel(get(), id, 'av'),
        audioKind: avOptions.audioKind === 'music' ? 'music' : 'narration',
        voice: voiceFor(
          get().models.find((m) => m.id === pickedModel(get(), id, 'av')),
          avOptions.voice,
        ),
        seconds: avOptions.durationSec,
      })
      set((s) => ({ artifacts: [toArtifact(row), ...s.artifacts] }))
      finishMediaTurn(set, id, answerId, [row.id], false)
      await get().loadSessions()
      // The server's rows carry the message ids and the settled charge.
      await get().openSession(id)
      // The sidebar balance is the account's, not a turn's: re-read it after the charge.
      await get().refreshMe().catch(() => {})
    } catch (err) {
      failMediaTurn(set, id, promptId, answerId, mediaFailure(err, tr('오디오를 만들지 못했습니다. 잠시 뒤 다시 시도하세요.'), tr))
    } finally {
      endRun(set, id)
    }
  },
  generateImages: async (sessionId, prompt, opts = {}) => {
    const { imageOptions, modelByKind } = get()
    const fresh = sessionId ? null : await get().newSession(opts.startIn ?? 'image', { projectId: opts.projectId ?? null })
    let id: string
    try {
      id = await get().ensureSession(sessionId ?? fresh!)
    } catch (err) {
      if (fresh) void get().deleteSession(fresh)
      set({ mediaError: errorMessage(err, tr('이미지를 만들지 못했습니다. 잠시 뒤 다시 시도하세요.')) })
      return
    }
    if (fresh) opts.onSession?.(id)
    const { promptId, answerId } = beginMediaTurn(set, id, prompt, 'image')
    beginRun(set, id)
    try {
      // Figure chips go to a language model as a flowchart drawn with the deck-export shapes, unless the picked
      // picture model is an outside one: that model draws the figure itself (the server checks its labels).
      const imageModel = pickedModel(get(), id, 'image')
      const figure =
        opts.raw || modelDrawsFigure(get().models.find((m) => m.id === imageModel))
          ? undefined
          : FIGURE_STYLES[imageOptions.style]
      if (figure) {
        try {
          const rows = [await drawFigure(id, prompt, figure, modelByKind.chat || undefined)]
          set((s) => ({ artifacts: [...rows.map(toArtifact), ...s.artifacts] }))
          finishMediaTurn(set, id, answerId, rows.map((row) => row.id), false)
          await get().loadSessions()
          await get().openSession(id)
        } catch (err) {
          // The drawing step's own sentences are ours to show; server text is not.
          const said =
            err instanceof ApiError
              ? mediaFailure(err, tr('도식을 만들지 못했습니다. 잠시 뒤 다시 시도하세요.'), tr)
              : err instanceof Error && err.message
                ? err.message
                : tr('도식을 만들지 못했습니다. 잠시 뒤 다시 시도하세요.')
          failMediaTurn(set, id, promptId, answerId, said)
        }
        return
      }
      const rows = await sessionsApi.images(id, {
        prompt,
        model: imageModel,
        aspect: servedAspect(
          imageOptions.aspect,
          get().models.find((m) => m.id === imageModel),
        ),
        style: opts.raw ? '없음' : imageOptions.style,
        labels: imageOptions.labels,
        count: 1,
        raw: opts.raw,
      })
      set((s) => ({ artifacts: [...rows.map(toArtifact), ...s.artifacts] }))
      finishMediaTurn(
        set,
        id,
        answerId,
        rows.map((row) => row.id),
        rows.length < 1,
      )
      await get().loadSessions()
      // The server's rows carry the message ids and the settled charge.
      await get().openSession(id)
      await get().refreshMe().catch(() => {})
    } catch (err) {
      failMediaTurn(set, id, promptId, answerId, mediaFailure(err, tr('이미지를 만들지 못했습니다. 잠시 뒤 다시 시도하세요.'), tr))
    } finally {
      endRun(set, id)
    }
  },
  imageOptions: { aspect: '16:9', style: '자동', labels: 'auto' },
  setImageOptions: (patch) => set((s) => ({ imageOptions: { ...s.imageOptions, ...patch } })),
  imageEdit: null,
  setImageEdit: (source) => set({ imageEdit: source }),
  editImage: async (sessionId, prompt, source) => {
    let id: string
    try {
      id = await get().ensureSession(sessionId)
    } catch (err) {
      set({ mediaError: errorMessage(err, tr('이미지를 수정하지 못했습니다. 잠시 뒤 다시 시도하세요.')) })
      return
    }
    const { promptId, answerId } = beginMediaTurn(set, id, prompt, 'image_edit')
    beginRun(set, id)
    try {
      const session = get().sessions.find((c) => c.id === id)
      const rows = await sessionsApi.images(id, {
        prompt,
        model: imageModelId(session, get().modelByKind) || undefined,
        aspect: '1:1',
        style: '',
        count: 1,
        raw: true,
        ...(source.artifactId
          ? { sourceArtifactId: source.artifactId }
          : { sourceFileId: source.fileId ?? undefined }),
      })
      set((s) => ({
        artifacts: [...rows.map(toArtifact), ...s.artifacts],
        imageEdit: s.imageEdit?.sessionId === sessionId ? null : s.imageEdit,
      }))
      finishMediaTurn(set, id, answerId, rows.map((row) => row.id), rows.length < 1)
      await get().loadSessions()
      await get().openSession(id)
    } catch (err) {
      failMediaTurn(set, id, promptId, answerId, mediaFailure(err, tr('이미지를 수정하지 못했습니다. 잠시 뒤 다시 시도하세요.'), tr))
    } finally {
      endRun(set, id)
    }
  },
  avOptions: {
    durationSec: 30,
    audioKind: 'narration',
    voice: 'alloy',
  },
  setAvOptions: (patch) => set((s) => ({ avOptions: { ...s.avOptions, ...patch } })),
  clearMediaError: () => set({ mediaError: null }),
}) satisfies Partial<State>
