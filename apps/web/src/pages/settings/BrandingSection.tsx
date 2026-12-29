import { Trash2, Upload } from 'lucide-react'
import { useRef, useState } from 'react'
import { Brand } from '@/components/layout/Brand'
import { Button, Field, Input } from '@/components/ui'
import { adminApi, type SystemSettings } from '@/lib/api'
import { useMarkUnsaved } from '@/lib/unsaved'
import { useServerValue } from '@/lib/useServerValue'
import { useT } from '@/lib/useT'
import { useStore } from '@/store/useStore'

/** Service name and logo; clearing the logo reverts to the default mark. */
export function BrandingSection({
  settings,
  onSaved,
}: {
  settings: SystemSettings | null
  onSaved: () => Promise<void>
}) {
  const t = useT()
  const refreshConfig = useStore((s) => s.refreshConfig)
  const [name, setName] = useState('')
  const [contact, setContact] = useState('')
  const badContact = contact.trim() !== '' && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(contact.trim())
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const fileRef = useRef<HTMLInputElement>(null)

  useServerValue(settings?.brand.name, setName)
  useServerValue(settings ? (settings.contact.source === 'database' ? settings.contact.email : '') : undefined, setContact)

  useMarkUnsaved(
    'system.branding',
    !!settings &&
      (name !== settings.brand.name ||
        contact !== (settings.contact.source === 'database' ? settings.contact.email : '')),
  )

  if (!settings) return null

  const run = async (fn: () => Promise<unknown>) => {
    setBusy(true)
    setError(null)
    try {
      await fn()
      await onSaved()
      await refreshConfig()
    } catch (e) {
      setError(e instanceof Error ? e.message : t('완료하지 못했습니다. 잠시 뒤 다시 시도하세요.'))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="space-y-4">
      <div className="rounded-control border border-line bg-panel p-4">
        <p className="mb-3 text-sm text-muted">{t('미리보기')}</p>
        <Brand name={name.trim() || 'KloudChat'} logo={settings.brand.logo} size="md" />
      </div>

      <Field label={t('서비스 이름')} hint={t('사이드바와 로그인 화면에 표시됩니다.')}>
        <div className="flex items-center gap-2">
          <Input
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="KloudChat"
            maxLength={40}
          />
          <Button
            disabled={busy}
            title={busy ? t('설정을 불러오거나 저장하는 중입니다') : undefined}
            onClick={() => void run(() => adminApi.updateSettings({ brandName: name.trim() }))}
          >
            {t('저장')}
          </Button>
        </div>
      </Field>

      <Field
        label={t('문의 이메일')}
        hint={t('승인 대기 화면의 「관리자에게 문의」에 연결되는 이메일 주소입니다. 비워 두면 첫 관리자 계정의 주소를 사용합니다.')}
        error={badContact ? t('올바른 이메일 주소를 입력하세요.') : null}
      >
        <div className="flex items-center gap-2">
          <Input
            type="email"
            value={contact}
            onChange={(e) => setContact(e.target.value)}
            placeholder={settings.contact.email || 'admin@example.com'}
            className="font-mono text-base"
          />
          <Button
            disabled={busy || badContact}
            title={busy ? t('설정을 불러오거나 저장하는 중입니다') : badContact ? t('올바른 이메일 주소를 입력하세요.') : undefined}
            onClick={() => void run(() => adminApi.updateSettings({ contactEmail: contact.trim() }))}
          >
            {t('저장')}
          </Button>
        </div>
      </Field>

      <Field label={t('로고')} hint={t('PNG, JPG, WebP · 2MB 이하. 정사각형에 가까운 이미지를 권장합니다.')}>
        <div className="flex items-center gap-2">
          <input
            ref={fileRef}
            type="file"
            accept="image/png,image/jpeg,image/webp"
            className="hidden"
            onChange={(e) => {
              const file = e.target.files?.[0]
              e.target.value = ''
              if (file) void run(() => adminApi.uploadLogo(file))
            }}
          />
          <Button variant="ghost" disabled={busy}
            title={busy ? t('설정을 불러오거나 저장하는 중입니다') : undefined} onClick={() => fileRef.current?.click()}>
            <Upload size={14} />
            {t('이미지 올리기')}
          </Button>
          {settings.brand.logo && (
            <Button variant="ghost" disabled={busy}
            title={busy ? t('설정을 불러오거나 저장하는 중입니다') : undefined} onClick={() => void run(adminApi.deleteLogo)}>
              <Trash2 size={14} />
              {t('기본으로 되돌리기')}
            </Button>
          )}
        </div>
      </Field>

      {error && (
        <p className="rounded-control border border-danger/25 bg-danger/5 px-3 py-2 text-base text-danger">
          {error}
        </p>
      )}
    </div>
  )
}
