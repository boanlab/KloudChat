/** Composer picker filter and pre-upload refusals: binaries, archives, empty files and files over the upload limit. */

import { overLimit } from './uploadLimit'

const DOCUMENTS = ['.pdf', '.hwp', '.hwpx', '.docx', '.pptx', '.xlsx', '.doc', '.ppt', '.xls', '.csv', '.tsv']
const TEXT = [
  '.txt', '.md', '.markdown', '.json', '.yaml', '.yml', '.toml', '.ini', '.log', '.py', '.js', '.ts',
  '.tsx', '.jsx', '.java', '.c', '.h', '.cpp', '.go', '.rs', '.rb', '.sh', '.sql', '.html', '.css',
  '.xml', '.tex', '.r',
]

/** The picker's filter; the system dialog still offers 「모든 파일」. */
export const ATTACH_ACCEPT = [...DOCUMENTS, ...TEXT, 'text/*', 'image/*', 'audio/*', 'video/*'].join(',')

const BINARY = new Set([
  '.exe', '.dll', '.msi', '.bat', '.cmd', '.com', '.scr', '.app', '.dmg', '.pkg', '.apk', '.ipa',
  '.bin', '.iso', '.img', '.zip', '.7z', '.rar', '.tar', '.gz', '.tgz', '.bz2', '.xz', '.jar',
  '.so', '.dylib', '.class', '.o', '.obj',
])

const SUPPORTED_FORMATS = 'PDF·한글(HWP·HWPX)·Word·Excel·PowerPoint·텍스트·CSV·이미지·녹음'

/** Why `file` is not uploaded, or null when it may be. */
export function attachRefusal(file: File, t: (key: string) => string): string | null {
  if (file.size === 0) return t('빈 파일입니다')
  const tooLarge = overLimit(file)
  if (tooLarge) return tooLarge
  const dot = file.name.lastIndexOf('.')
  const suffix = dot >= 0 ? file.name.slice(dot).toLowerCase() : ''
  if (BINARY.has(suffix)) {
    return t('지원하지 않는 형식입니다. {formats} 파일을 올리세요.').replace('{formats}', t(SUPPORTED_FORMATS))
  }
  return null
}
