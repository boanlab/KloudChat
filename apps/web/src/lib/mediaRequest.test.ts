import { describe, expect, it } from 'vitest'
import { askedMedia } from './mediaRequest'

describe('askedMedia', () => {
  it.each([
    ['고양이 그려 줘', 'image'],
    ['학과 홍보 포스터를 만들어 주세요', 'image'],
    ['Draw a cat on a sofa', 'image'],
    ['잔잔한 배경음악 만들어 줘', 'av'],
    ['Create a short narration for the intro', 'av'],
  ])('%s → %s', (text, kind) => expect(askedMedia(text)).toBe(kind))

  it.each([
    '매출 그래프 그려 줘', '로그인 흐름도를 그려 주세요', '표로 만들어 줘', '이미지 파일을 줄이는 방법 알려 줘',
    '사진 속 글자를 읽어 줘', 'Draw a flowchart of the login', '보고서를 작성해 주세요',
  ])('%s stays a chat question', (text) => expect(askedMedia(text)).toBeNull())
})
