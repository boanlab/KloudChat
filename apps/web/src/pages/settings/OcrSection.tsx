import { ScanText } from 'lucide-react'
import { useState } from 'react'
import { Button, Card, Field, Input, Select, Switch } from '@/components/ui'
import { adminApi, errorMessage, type SystemSettings } from '@/lib/api'
import { useMarkUnsaved } from '@/lib/unsaved'
import { useServerValue } from '@/lib/useServerValue'
import { useT } from '@/lib/useT'

type Ocr = SystemSettings['ocr']

const MODE_LABEL: Record<Ocr['mode'], string> = {
  both: 'OCR 엔진 + 비전 모델',
  engine: 'OCR 엔진만',
  vision: '비전 모델만',
}

/** On/off, readers, which model may see a page. */
export function OcrSection({
  settings,
  onSaved,
}: {
  settings: SystemSettings | null
  onSaved: () => Promise<void>
}) {
  const t = useT()
  const [enabled, setEnabled] = useState(true)
  const [mode, setMode] = useState<Ocr['mode']>('both')
  const [visionModel, setVisionModel] = useState('')
  const [maxPages, setMaxPages] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [saved, setSaved] = useState(false)

  useServerValue(settings?.ocr.enabled, setEnabled)
  useServerValue(settings?.ocr.mode, setMode)
  useServerValue(settings?.ocr.visionModel, setVisionModel)
  useServerValue(settings ? String(settings.ocr.maxPages) : undefined, setMaxPages)

  useMarkUnsaved(
    'system.ocr',
    !!settings &&
      (enabled !== settings.ocr.enabled ||
        mode !== settings.ocr.mode ||
        visionModel !== settings.ocr.visionModel ||
        maxPages !== String(settings.ocr.maxPages)),
  )

  if (!settings) return null
  const ocr = settings.ocr

  const save = async () => {
    setBusy(true)
    setError(null)
    setSaved(false)
    try {
      await adminApi.updateSettings({
        ocrEnabled: enabled ? '1' : '0',
        ocrMode: mode,
        ocrVisionModel: visionModel,
        ocrMaxPages: maxPages.trim(),
      })
      await onSaved()
      setSaved(true)
    } catch (err) {
      setError(errorMessage(err, t('저장하지 못했습니다. 잠시 뒤 다시 시도하세요.')))
    } finally {
      setBusy(false)
    }
  }

  const inForce = !ocr.modeInForce
    ? t('현재 텍스트를 인식할 수 없습니다. 아래 주소나 비전 모델을 확인하세요.')
    : t('현재 방식: {mode}').replace('{mode}', t(MODE_LABEL[ocr.modeInForce]))

  return (
    <Card className="space-y-4 p-4" data-section="ocr">
      <div className="flex items-start gap-3">
        <div className="grid size-9 shrink-0 place-items-center rounded-control bg-accent-soft text-accent max-sm:hidden">
          <ScanText size={17} />
        </div>
        <div className="min-w-0 flex-1">
          <p className="text-base font-medium">{t('텍스트 인식(OCR)')}</p>
          <p className="text-sm text-muted">
            {t('스캔한 PDF와 문서 사진의 텍스트를 인식해 검색할 수 있게 합니다. 인식하기 어려운 페이지는 비전 모델이 다시 처리합니다.')}
          </p>
        </div>
        <Switch checked={enabled} onChange={setEnabled} label={t('텍스트 인식(OCR)')} />
      </div>

      <div className="grid gap-4 border-t border-line pt-4 lg:grid-cols-3">
        <Field label={t('인식 방식')}>
          <Select value={mode} onChange={(e) => setMode(e.target.value as Ocr['mode'])} aria-label={t('인식 방식')}>
            {(Object.keys(MODE_LABEL) as Ocr['mode'][]).map((key) => (
              <option key={key} value={key}>
                {t(MODE_LABEL[key])}
              </option>
            ))}
          </Select>
        </Field>
        <Field
          label={t('비전 모델')}
          hint={t('이미지를 인식하는 내부 모델만 선택할 수 있습니다. 페이지 이미지는 외부로 전송되지 않습니다.')}
        >
          <Select value={visionModel} onChange={(e) => setVisionModel(e.target.value)} aria-label={t('비전 모델')}>
            <option value="">
              {ocr.visionChoices.length
                ? t('자동 ({name})').replace(
                    '{name}',
                    (ocr.visionChoices.find((m) => m.id === ocr.visionModelInForce) ?? ocr.visionChoices[0]).label,
                  )
                : t('사용할 수 있는 모델 없음')}
            </option>
            {visionModel && !ocr.visionChoices.some((m) => m.id === visionModel) && (
              <option value={visionModel}>
                {visionModel} · {t('현재 사용 불가')}
              </option>
            )}
            {ocr.visionChoices.map((model) => (
              <option key={model.id} value={model.id}>
                {model.label}
              </option>
            ))}
          </Select>
        </Field>
        <Field label={t('문서당 최대 인식 페이지 수')} hint={t('1~2000페이지')}>
          <Input
            type="number"
            min={1}
            max={2000}
            value={maxPages}
            onChange={(e) => setMaxPages(e.target.value)}
            aria-label={t('문서당 최대 인식 페이지 수')}
          />
        </Field>
      </div>

      <div className="flex flex-wrap items-center gap-3 border-t border-line pt-4">
        <p className="min-w-0 flex-1 max-sm:basis-32 text-sm text-muted" role="status">
          {inForce}
          {!ocr.engineConfigured && ` ${t('OCR 엔진 주소가 없어 PDF 페이지는 인식할 수 없습니다. 사진만 비전 모델로 인식합니다.')}`}
        </p>
        {error && <p className="text-sm text-danger">{error}</p>}
        {saved && !error && <p className="text-sm text-success">{t('저장했습니다')}</p>}
        <Button disabled={busy} onClick={() => void save()}>
          {t('저장')}
        </Button>
      </div>
    </Card>
  )
}
