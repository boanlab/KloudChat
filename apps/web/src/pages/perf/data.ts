import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  type PerfChart,
  type PerfLevel,
  type PerfOverview,
  type PerfPoint,
  type PerfRange,
  errorMessage,
  perfApi,
} from '@/lib/api'
import { useT } from '@/lib/useT'
import { SERIES } from './format'

const REFRESH_MS = 60_000

export interface Line {
  name: string
  color: string
  points: PerfPoint[]
}


/** One overview per screen: range, 60 s refresh, time span and the hover shared by its charts. */
export function usePerfOverview() {
  const t = useT()
  const [range, setRange] = useState<PerfRange>('1h')
  const [data, setData] = useState<PerfOverview | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)
  const [hover, setHover] = useState<number | null>(null)

  const asked = useRef(0)
  const load = useCallback(async () => {
    // a slower answer for another period never replaces the one asked last
    const mine = ++asked.current
    try {
      const found = await perfApi.overview(range)
      if (mine !== asked.current) return
      setData(found)
      setError(null)
    } catch (err) {
      if (mine !== asked.current) return
      setError(errorMessage(err, t('성능 지표를 불러오지 못했습니다. 잠시 뒤 다시 시도하세요.')))
    }
  }, [range, t])

  const refresh = useCallback(async () => {
    setLoading(true)
    await load()
    setLoading(false)
  }, [load])

  useEffect(() => {
    void load()
    const id = window.setInterval(() => {
      if (document.visibilityState === 'visible') void load()
    }, REFRESH_MS)
    return () => window.clearInterval(id)
  }, [load])

  const span = useMemo<[number, number]>(() => {
    const end = data ? new Date(data.generatedAt).getTime() : 0
    const seconds = { '1h': 3600, '24h': 86400, '7d': 7 * 86400, '30d': 30 * 86400 }[range]
    return [end - seconds * 1000, end]
  }, [data, range])

  const last = data?.collector.lastSampleAt
  const stale = !data || !last || new Date(data.generatedAt).getTime() - new Date(last).getTime() > 5 * 60_000

  return { range, setRange, data, error, loading, refresh, span, hover, setHover, stale }
}

export type PerfData = ReturnType<typeof usePerfOverview>

/** Fixed slot order (server sends ≤ six series). */
export function colorsOf(series: PerfChart['series']): (name: string) => string {
  const slots = new Map(series.map((s, i) => [s.name, SERIES[Math.min(i, SERIES.length - 1)]]))
  return (name) => slots.get(name) ?? SERIES[0]
}

export function toLines(
  series: PerfChart['series'],
  colorOf: (name: string) => string,
  t: (text: string) => string,
): Line[] {
  // Only the label part is translated.
  const label = (name: string) => {
    const [head, ...rest] = name.split(' · ')
    return [t(head), ...rest].join(' · ')
  }
  return series.map((s) => ({ name: label(s.name), color: colorOf(s.name), points: s.points }))
}

/** A chart's series, kept to `only` when given; null when nothing is left. */
export function seriesOf(data: PerfOverview | null, key: string, only?: string[]): PerfChart | null {
  const chart = data?.charts.find((c) => c.key === key)
  if (!chart) return null
  if (!only) return chart
  const series = chart.series.filter((s) => only.includes(s.name))
  return series.length ? { ...chart, series } : null
}

export const LEVEL_TONE: Record<PerfLevel, 'success' | 'warn' | 'danger' | 'neutral'> = {
  ok: 'success',
  warn: 'warn',
  critical: 'danger',
  info: 'neutral',
}

export function statusLabel(status: PerfOverview['status'], t: (text: string) => string): string {
  return { ok: t('정상'), warn: t('주의'), critical: t('과부하') }[status]
}

export function levelLabel(level: PerfLevel, t: (text: string) => string): string {
  return level === 'critical' ? t('과부하') : level === 'warn' ? t('주의') : t('참고')
}
