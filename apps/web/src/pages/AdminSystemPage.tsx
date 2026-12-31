import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react'
import { Navigate, NavLink, Route, Routes, useLocation } from 'react-router-dom'
import { PageBody } from '@/components/layout/AppShell'
import { TopBar } from '@/components/layout/TopBar'
import { PageHeader } from '@/components/ui'
import { adminApi, errorMessage, type SystemSettings } from '@/lib/api'
import { cn } from '@/lib/utils'
import { useT, useTIn } from '@/lib/useT'
import { BrandingSection } from './settings/BrandingSection'
import { FeaturesSection } from './settings/FeaturesSection'
import { LegalSection } from './settings/LegalSection'
import { MailSection } from './settings/MailSection'
import { ModelPicksSection } from './settings/ModelPicksSection'
import { ModelRolesSection } from './settings/ModelRolesSection'
import { ProxySection } from './settings/ProxySection'
import { SecuritySection } from './settings/SecuritySection'
import { SignupSection } from './settings/SignupSection'
import { ToolsSection } from './settings/ToolsSection'
import { OcrSection } from './settings/OcrSection'
import { SettingsFetchNotice, type SettingsFetch } from './settings/SettingsFetch'

const tabs = [
  { to: '/admin/system', label: '프록시', end: true },
  { to: '/admin/system/models', label: '모델', end: false },
  { to: '/admin/system/features', label: '기능', end: false },
  { to: '/admin/system/policy', label: '정책', end: false },
  { to: '/admin/system/signup', label: '회원 가입', end: false },
  { to: '/admin/system/legal', label: '약관·안내', end: false },
  { to: '/admin/system/mail', label: '메일', end: false },
  { to: '/admin/system/branding', label: '브랜딩', end: false },
]

function Group({
  title,
  description,
  children,
}: {
  title: string
  description?: string
  children: ReactNode
}) {
  return (
    <div>
      <h2 className={cn('text-base font-medium', description ? 'mb-1' : 'mb-4')}>{title}</h2>
      {description && <p className="mb-4 text-base text-muted max-sm:text-sm">{description}</p>}
      {children}
    </div>
  )
}

export function AdminSystemPage() {
  const t = useT()
  const tTab = useTIn('settings')
  const strip = useRef<HTMLElement>(null)
  const { pathname } = useLocation()
  // The open page's name stays in view.
  useEffect(() => {
    strip.current?.querySelector<HTMLElement>('[aria-current="page"]')?.scrollIntoView?.({ block: 'nearest', inline: 'center' })
  }, [pathname])
  // Shared by tabs; a save in one refreshes the others.
  const [settings, setSettings] = useState<SystemSettings | null>(null)
  // Our own API's answer, not LiteLLM's: a failed fetch is said, never left as 「확인하는 중」.
  const [status, setStatus] = useState<SettingsFetch>({ loading: true, error: null, checkedAt: null })
  const reload = useCallback(async () => {
    setStatus((f) => ({ ...f, loading: true }))
    try {
      const data = await adminApi.settings()
      setSettings(data)
      setStatus({ loading: false, error: null, checkedAt: new Date().toISOString() })
    } catch (err) {
      setStatus((f) => ({ ...f, loading: false, error: errorMessage(err, t('설정을 불러오지 못했습니다. 잠시 뒤 다시 시도하세요.')) }))
    }
  }, [t])

  useEffect(() => {
    void reload()
  }, [reload])

  const here = useLocation().pathname.replace(/\/$/, '')
  // Proxy says it in its status card; routing does not read these settings.
  const notice = status.error && !['/admin/system', '/admin/system/routing'].includes(here)

  return (
    <>
      <TopBar left={<span className="text-base font-medium">{t('시스템 설정')}</span>} />
      <PageBody>
        <PageHeader
          title={t('시스템 설정')}
          description={t('서비스 전체에 적용되며, 저장하면 바로 반영됩니다.')}
        />

        {/* Links to pages: a nav with aria-current, not tabs. A phone scrolls them in one row. */}
        <nav ref={strip} aria-label={t('시스템 메뉴')} className="mb-5 flex gap-1 border-b border-line overflow-x-auto max-sm:pr-8 max-sm:[mask-image:linear-gradient(to_right,#000_calc(100%_-_2rem),transparent)] [scrollbar-width:none]">
          {tabs.map((tab) => (
            <NavLink
              key={tab.to}
              to={tab.to}
              end={tab.end}
              className={({ isActive }) =>
                cn(
                  '-mb-px shrink-0 whitespace-nowrap border-b-2 px-3 py-2 text-base font-medium transition-colors',
                  isActive
                    ? 'border-accent text-fg'
                    : 'border-transparent text-muted hover:text-fg',
                )
              }
            >
              {tTab(tab.label)}
            </NavLink>
          ))}
        </nav>

        {notice && <SettingsFetchNotice status={status} settings={settings} onRetry={() => void reload()} />}

        <Routes>
          <Route index element={<ProxySection settings={settings} status={status} reload={reload} />} />
          <Route
            path="models"
            element={
              <Group
                title={tTab('모델')}
              >
                <div className="space-y-5">
                  <ModelRolesSection settings={settings} onSaved={reload} failed={!!status.error} />
                  <ModelPicksSection />
                </div>
              </Group>
            }
          />
          <Route
            path="features"
            element={
              <div className="space-y-5">
                <Group
                  title={t('사용할 기능')}
                >
                  <FeaturesSection settings={settings} onSaved={reload} />
                </Group>
                <Group
                  title={t('기능 연동')}
                  description={t('웹 검색, 문서 가져오기, 코드 실행, 심층 조사, 자료 검색, 텍스트 인식(OCR)을 연결합니다.')}
                >
                  <ToolsSection settings={settings} onSaved={reload} />
                </Group>
                <Group
                  title={t('텍스트 인식(OCR)')}
                  description={t('스캔 문서와 문서 사진의 텍스트를 인식하는 방식과 모델을 설정합니다.')}
                >
                  <OcrSection settings={settings} onSaved={reload} />
                </Group>
              </div>
            }
          />
          <Route
            path="branding"
            element={
              <Group
                title={t('브랜딩')}
              >
                <BrandingSection settings={settings} onSaved={reload} />
              </Group>
            }
          />
          <Route path="mail" element={<MailSection settings={settings} reload={reload} />} />
          <Route
            path="signup"
            element={
              <Group
                title={t('회원 가입')}
              >
                <SignupSection settings={settings} onSaved={reload} />
              </Group>
            }
          />
          <Route
            path="legal"
            element={
              <Group title={t('약관·안내')} description={t('개인정보 처리방침과 이용약관 등 이용자에게 공개할 문서를 작성하고 게시합니다.')}>
                <LegalSection />
              </Group>
            }
          />
          <Route
            path="policy"
            element={
              <Group
                title={t('정책')}
              >
                <SecuritySection />
              </Group>
            }
          />
          <Route path="*" element={<Navigate to="/admin/system" replace />} />
        </Routes>
      </PageBody>
    </>
  )
}
