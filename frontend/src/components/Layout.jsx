import { NavLink, useNavigate } from 'react-router-dom'
import { Briefcase, Sparkles, Building2, LogOut, Activity, UserCircle } from 'lucide-react'
import { useAuth } from '../context/AuthContext'

const NAV = [
  { to: '/match', icon: Briefcase, label: '공고 매칭' },
  { to: '/mentor', icon: Sparkles, label: '커리어 멘토' },
  { to: '/company', icon: Building2, label: '기업 분석' },
  { to: '/me', icon: UserCircle, label: '마이페이지' },
]

export default function Layout({ children }) {
  const navigate = useNavigate()
  const { user, logout } = useAuth()

  const handleLogout = () => {
    logout()
    navigate('/login', { replace: true })
  }

  const name = user?.name?.trim() || '사용자'
  const initial = (user?.name || user?.email || '?').trim().slice(0, 1).toUpperCase()
  const skillCount = Array.isArray(user?.skills) ? user.skills.length : 0
  const profileLine = [user?.target_category, `스킬 ${skillCount}개`].filter(Boolean).join(' · ')

  return (
    <div className="flex min-h-screen flex-col bg-canvas md:h-screen md:flex-row md:overflow-hidden">
      <aside className="flex flex-shrink-0 flex-col gap-6 border-b border-line bg-surface px-4 py-6 md:w-60 md:border-b-0 md:border-r">
        <div className="flex items-center gap-2.5 px-2">
          <Activity className="text-brand" size={24} strokeWidth={2.2} aria-hidden="true" />
          <span className="text-[19px] font-bold tracking-tight">JobFit</span>
        </div>

        {user && (
          <div className="flex items-center gap-3 rounded-xl bg-canvas p-3">
            <span className="flex h-10 w-10 flex-shrink-0 items-center justify-center rounded-full bg-brand text-[15px] font-bold text-white">
              {initial}
            </span>
            <div className="min-w-0">
              <p className="truncate text-sm font-semibold">{name}</p>
              <p className="mt-0.5 truncate text-xs text-muted">{profileLine}</p>
            </div>
          </div>
        )}

        <nav aria-label="주 메뉴" className="flex flex-col gap-1">
          {NAV.map(({ to, icon: Icon, label }) => (
            <NavLink
              key={to}
              to={to}
              className={({ isActive }) =>
                `flex h-11 items-center gap-3 rounded-[10px] px-3 text-sm font-medium transition-colors ${
                  isActive ? 'bg-ink text-white' : 'text-body hover:bg-soft hover:text-ink'
                }`
              }
            >
              <Icon size={18} strokeWidth={2} aria-hidden="true" />
              {label}
            </NavLink>
          ))}
        </nav>

        <button
          type="button"
          onClick={handleLogout}
          className="flex h-11 items-center gap-3 rounded-[10px] px-3 text-sm font-medium text-muted transition-colors hover:bg-soft hover:text-ink md:mt-auto"
        >
          <LogOut size={18} strokeWidth={2} aria-hidden="true" />
          로그아웃
        </button>
      </aside>

      <main className="min-h-0 min-w-0 flex-1 overflow-y-auto px-4 py-8 sm:px-8 md:py-10">{children}</main>
    </div>
  )
}
