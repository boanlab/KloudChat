/** Figures drawn from a description. */
import { ApiError, sessionsApi } from '@/lib/api'
import type { ArtifactRow } from '@/lib/api'
import { tr } from '@/store/state'

/** Why a figure came back undrawn, in the person's words. */
const FIGURE_UNDRAWABLE = '이 도식은 그릴 수 없습니다. 단계를 줄여 다시 시도하세요.'

const FIGURE_UNRENDERED = '지금은 도식을 그릴 수 없습니다. 잠시 뒤 다시 시도하세요.'

/** Description → flowchart → PNG drawn with the .pptx export's shapes, kept with its source; undrawable figures refused. */
export async function drawFigure(
  sessionId: string,
  description: string,
  figure: string,
  model: string | undefined,
): Promise<ArtifactRow> {
  // The card writes 「이름표 언어: 영어」 into the request.
  const language = /이름표 언어\s*[:：]\s*영어|Label language\s*[:：]\s*English/i.test(description)
    ? 'en'
    : 'ko'
  try {
    const written = await sessionsApi.diagram(sessionId, { description, figure, model, language })
    if (!written.artifact) throw new Error(tr(FIGURE_UNRENDERED))
    return written.artifact
  } catch (err) {
    if (err instanceof ApiError && err.detail === 'diagram_not_drawable') throw new Error(tr(FIGURE_UNDRAWABLE))
    if (err instanceof ApiError && err.detail === 'diagram_unrendered') throw new Error(tr(FIGURE_UNRENDERED))
    throw err
  }
}
