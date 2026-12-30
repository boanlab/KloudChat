const MAKE_KO = '(?:그려|만들어|생성해|제작해)'
const PICTURE_KO = new RegExp(`(?:그림|이미지|사진|일러스트|포스터|로고|삽화|캐릭터)[을를]?[^.\\n]{0,15}${MAKE_KO}`)
const DRAW_KO = /그려\s?(?:줘|주세요|주실|봐|달라)/
const SOUND_KO = new RegExp(`(?:음악|노래|배경음악?|내레이션|나레이션|오디오)[을를]?[^.\\n]{0,15}${MAKE_KO}`)
const PICTURE_EN = /\b(?:draw|paint|illustrate|(?:make|create|generate|design)\b[^.\n]{0,40}\b(?:image|picture|illustration|logo|poster|photo))\b/i
const SOUND_EN = /\b(?:make|create|generate|compose)\b[^.\n]{0,40}\b(?:music|song|narration|audio)\b/i
/** Drawn by the chat itself, as text or code. */
const DRAWN_IN_CHAT = /그래프|차트|표[를로 ]|도표|다이어그램|흐름도|순서도|구조도|개념도|도식|마인드맵|mermaid|svg|html|코드|\b(?:chart|graph|diagram|table|flowchart|code)\b/i

/** The maker a typed chat sentence seems to ask for. Only offered: making costs credits. */
export function askedMedia(text: string): 'image' | 'av' | null {
  const s = text.trim()
  if (s.length < 5 || s.length > 1000) return null
  if (SOUND_KO.test(s) || SOUND_EN.test(s)) return 'av'
  if (DRAWN_IN_CHAT.test(s)) return null
  return PICTURE_KO.test(s) || DRAW_KO.test(s) || PICTURE_EN.test(s) ? 'image' : null
}
