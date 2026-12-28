/** Markdown as plain and as speakable text, for reading aloud. */
import { forSpeech } from './speechKo'

const CITATION = /\[\^?\d+(?:\s*[,\-–]\s*\d+)*\]/g
const LINK = /!?\[([^\]]*)\]\([^)]*\)/g
const BARE_URL = /https?:\/\/\S+/g

/** One markdown chunk as plain text: no code, tables, links, citation numbers or markup; wording untouched. */
export function plainText(markdown: string): string {
  const lines = markdown.split('\n').flatMap((raw) => {
    const line = raw.trim()
    // Tables and rules are looked at, not listened to.
    if (!line || line.startsWith('|') || /^[-*_=\s|:]{3,}$/.test(line)) return []
    return [
      line
        .replace(/^#{1,6}\s+/, '')
        .replace(/^>\s?/, '')
        .replace(/^(?:[-*+•]|\d+[.)])\s+/, ''),
    ]
  })
  const plain = lines
    .join(' ')
    .replace(LINK, '$1')
    .replace(BARE_URL, '')
    .replace(CITATION, '')
    .replace(/`+/g, '')
    .replace(/(\*\*|__|~~)/g, '')
    .replace(/(^|\s)[*_]+|[*_]+(\s|$)/g, '$1$2')
    .replace(/\s+/g, ' ')
    .trim()
  return plain
}

/** One markdown chunk as spoken text: plain, with symbols, numbers and English made sayable. */
export function speakableText(markdown: string): string {
  return forSpeech(plainText(markdown))
}
