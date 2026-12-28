import { useCallback, useEffect, useState, type ReactNode } from 'react'
import { Navigate, NavLink, Route, Routes, useLocation } from 'react-router-dom'
import { PageBody } from '@/components/layout/AppShell'
import { TopBar } from '@/components/layout/TopBar'
import { PageHeader } from '@/components/ui'
import { adminApi, errorMessage, type SystemSettings } from '@/lib/api'
import { cn } from '@/lib/utils'
import { useT, useTIn } from '@/lib/useT'
import { SuperAgentSection } from './settings/SuperAgentSection'
import { BrandingSection } from './settings/BrandingSection'
import { FeaturesSection } from './settings/FeaturesSection'
import { MailSection } from './settings/MailSection'
import { ModelRolesSection } from './settings/ModelRolesSection'
import { ProxySection } from './settings/ProxySection'
import { SecuritySection } from './settings/SecuritySection'
import { SignupSection } from './settings/SignupSection'
import { ToolsSection } from './settings/ToolsSection'
import { OcrSection } from './settings/OcrSection'
import { SettingsFetchNotice, type SettingsFetch } from './settings/SettingsFetch'

const tabs = [
  { to: '/admin/system', label: '프록시', end: true },
  { to: '/admin/system/features', label: '기능', end: false },
  { to: '/admin/system/models', label: '모델', end: false },
  { to: '/admin/system/policy', label: '정책', end: false },
  { to: '/admin/system/routing', label: '라우팅', end: false },
  { to: '/admin/system/branding', label: '브랜딩', end: false },
  { to: '/admin/system/mail', label: '메일', end: false },
  { to: '/admin/system/signup', label: '회원 가입', end: false },
]

function Group({
  title,
  description,
  children,
}: {
  title: string
  description: string
  children: ReactNode
}) {
  return (
    <div>
      <h2 className="mb-1 text-base font-medium">{title}</h2>
      <p className="mb-4 text-base text-muted">{description}</p>
      {children}
    </div>
  )
}

export function AdminSystemPage() {
  const t = useT()
  const tTab = useTIn('settings')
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
          description={t('이 서비스 전체에 적용되는 설정입니다. 저장하면 바로 적용됩니다.')}
        />

        {/* Labels overflow a phone width, so a phone wraps them. Links to pages: a nav with aria-current, not tabs. */}
        <nav aria-label={t('시스템 메뉴')} className="mb-5 flex gap-1 border-b border-line max-sm:flex-wrap sm:overflow-x-auto [scrollbar-width:none]">
          {tabs.map((tab) => (
            <NavLink
              key={tab.to}
              to={tab.to}
              end={tab.end}
              className={({ isActive }) =>
                cn(
                  '-mb-px whitespace-nowrap border-b-2 px-3 py-2 text-base font-medium transition-colors',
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
                description={t('작업별로 사용할 모델을 지정합니다.')}
              >
                <ModelRolesSection settings={settings} onSaved={reload} failed={!!status.error} />
              </Group>
            }
          />
          <Route
            path="routing"
            element={
              <div className="space-y-5">
                <Group
                  title={t('모델 자동 라우팅')}
                  description={t('질문마다 작업에 맞는 모델과 추론 강도를 자동으로 선택합니다.')}
                >
                  <SuperAgentSection />
                </Group>
              </div>
            }
          />
          <Route
            path="features"
            element={
              <div className="space-y-5">
                <Group
                  title={t('사용할 기능')}
                  description={t('사용자에게 제공할 기능을 선택합니다.')}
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
                description={t('사이드바와 로그인 화면에 표시할 이름과 로고입니다.')}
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
                description={t('가입할 수 있는 사람과 이메일 주소, 이메일 확인 여부를 설정합니다.')}
              >
                <SignupSection settings={settings} onSaved={reload} />
              </Group>
            }
          />
          <Route
            path="policy"
            element={
              <Group
                title={t('정책')}
                description={t('대화에 적용할 개인정보 정책과 보관 기간을 설정합니다.')}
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
