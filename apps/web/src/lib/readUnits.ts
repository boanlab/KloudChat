/** What 「읽어 주기」 reads from each kind of text: a chat answer, a document's text. */
import type { ReadUnit } from './readAloud'

export const answerUnits = (content: string): ReadUnit[] => [{ text: content }]

/** An office document's text as the server read it: lines are paragraphs. */
export function documentUnits(title: string, text: string): ReadUnit[] {
  const body = text
    .split(/\n+/)
    .map((line) => line.trim())
    .filter(Boolean)
    .join('\n\n')
  return body ? [{ label: title, heading: title, text: body }] : []
}
