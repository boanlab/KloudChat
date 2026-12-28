import { useEffect, useRef } from 'react'
import { filesApi, type FileRow } from '@/lib/api'
import { isWatching, mediaNote, type MediaFields } from '@/lib/media'
import type { Translator } from '@/lib/useT'

/** What a file row says about its scanned pages being read (`services/ocr_jobs.py`). */
interface OcrFields extends MediaFields {
  id: string
  ocrState?: FileRow['ocrState']
  ocrTotal?: number
  ocrDone?: number
  ocrReview?: number
}

export const isReading = (file: OcrFields) =>
  file.ocrState === 'queued' || file.ocrState === 'running'

/** One short line on a file's reading, or null; failures shown by the file's own error. */
export function ocrNote(
  file: OcrFields,
  t: Translator,
): { text: string; tone: 'busy' | 'warn' | 'quiet' } | null {
  // an audio/video file says how far its reading is instead
  if (file.mediaState) return mediaNote(file, t)
  const total = file.ocrTotal ?? 0
  const done = file.ocrDone ?? 0
  if (isReading(file)) {
    return {
      text: t('텍스트 인식 중 {done}/{total}페이지')
        .replace('{done}', String(done))
        .replace('{total}', String(total)),
      tone: 'busy',
    }
  }
  if (file.ocrState !== 'done') return null
  const parts = [t('OCR로 인식')]
  if (done < total) parts.push(t.n('앞 {n}페이지까지', done))
  if (file.ocrReview) {
    parts.push(t.n('확인 필요 {n}페이지', file.ocrReview))
    return { text: parts.join(' · '), tone: 'warn' }
  }
  return { text: parts.join(' · '), tone: 'quiet' }
}

/** How often a screen asks after files still being read. */
const POLL_MS = 3000

/** Polls rows still being read (scans, or audio/video) until none remain; stops on unmount. */
export function useOcrProgress(rows: OcrFields[], onRow: (row: FileRow) => void) {
  const onRowRef = useRef(onRow)
  useEffect(() => {
    onRowRef.current = onRow
  })
  const reading = rows.filter((row) => isReading(row) || isWatching(row)).map((row) => row.id)
  const key = reading.join(',')
  useEffect(() => {
    if (!key) return
    const ids = key.split(',')
    let live = true
    const timer = window.setInterval(() => {
      for (const id of ids) {
        void filesApi
          .get(id)
          .then((row) => {
            if (live) onRowRef.current(row)
          })
          .catch(() => undefined)
      }
    }, POLL_MS)
    return () => {
      live = false
      window.clearInterval(timer)
    }
  }, [key])
}
