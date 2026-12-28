import { CircleCheck } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Button, Field, Textarea } from '@/components/ui'
import { useStore } from '@/store/useStore'
import { useMarkUnsaved } from '@/lib/unsaved'
import { errorMessage } from '@/lib/api'
import { useT } from '@/lib/useT'

const LIMIT = 1500

/** Prepended to every chat; documents take only the style. */
export function PersonalizationTab() {
  const t = useT()
  const { user, updateProfile } = useStore()
  const prefs = user?.preferences
  const [aboutMe, setAboutMe] = useState('')
  const [responseStyle, setResponseStyle] = useState('')
  const [busy, setBusy] = useState(false)
  const [saved, setSaved] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    setAboutMe(prefs?.aboutMe ?? '')
    setResponseStyle(prefs?.responseStyle ?? '')
  }, [prefs?.aboutMe, prefs?.responseStyle])

  const dirty =
    aboutMe !== (prefs?.aboutMe ?? '') || responseStyle !== (prefs?.responseStyle ?? '')
  useMarkUnsaved('personalization', dirty)

  const save = async () => {
    setBusy(true)
    setSaved(false)
    setError(null)
    try {
      await updateProfile({ preferences: { aboutMe, responseStyle } })
      setSaved(true)
    } catch (err) {
      setError(errorMessage(err, t('저장하지 못했습니다. 잠시 뒤 다시 시도하세요.')))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-base font-semibold">{t('개인 맞춤 설정')}</h2>
        <p className="text-sm text-muted">
          {t('모든 대화에 적용됩니다. 에이전트·프로젝트 지침이 있으면 그 지침을 우선합니다.')}
        </p>
      </div>

      <Field
        label={t('나에 대해 알아 두면 좋은 정보')}
        hint={t('하는 일, 전공, 관심사, 자주 사용하는 도구를 입력하세요. 대화에서만 사용됩니다.')}
      >
        <Textarea
          value={aboutMe}
          onChange={(e) => setAboutMe(e.target.value.slice(0, LIMIT))}
          rows={6}
          placeholder={t('예: 직장에서 기획 업무를 맡고 있습니다. 전문 용어보다 쉬운 표현이 좋고, 숫자는 표로 정리하면 이해하기 쉽습니다.')}
        />
        <p className="mt-1 text-right text-xs text-faint">{aboutMe.length}/{LIMIT}</p>
      </Field>

      <Field
        label={t('답변 방식')}
        hint={t('말투, 길이, 형식, 언어 등을 입력하세요. 대화와 문서에 모두 적용됩니다.')}
      >
        <Textarea
          value={responseStyle}
          onChange={(e) => setResponseStyle(e.target.value.slice(0, LIMIT))}
          rows={6}
          placeholder={t('예: 결론부터 짧게, 존댓말로 답변해 주세요. 어려운 용어는 풀어서 설명하고, 확실하지 않은 내용은 모른다고 말해 주세요.')}
        />
        <p className="mt-1 text-right text-xs text-faint">{responseStyle.length}/{LIMIT}</p>
      </Field>

      <div className="flex items-center gap-3">
        <Button
          variant="primary"
          disabled={busy || !dirty}
          title={!dirty ? t('변경된 내용이 없습니다') : busy ? t('저장 중…') : undefined}
          onClick={() => void save()}
        >
          {t('저장')}
        </Button>
        {error && <span role="alert" className="text-sm text-danger">{error}</span>}
        {saved && !dirty && (
          <span className="flex items-center gap-1.5 text-sm text-success">
            <CircleCheck size={14} />
            {t('저장했습니다. 다음 대화부터 적용됩니다.')}
          </span>
        )}
      </div>
    </div>
  )
}
