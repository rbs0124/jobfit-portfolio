import { NavLink, useNavigate } from 'react-router-dom'
import {
  Briefcase,
  Brain,
  Building2,
  LogOut,
  Activity,
  UserCircle,
} from 'lucide-react'
import { useAuth } from '../context/AuthContext'

const NAV = [
  { to: '/match', icon: Briefcase, label: '공고 매칭' },
  { to: '/mentor', icon: Brain, label: 'AI 커리어 멘토' },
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

  const initial = (user?.name || user?.email || '?').trim().slice(0, 1).toUpperCase()

  return (
    <div className="flex h-screen min-h-0 overflow-hidden bg-zinc-950 font-sans text-zinc-200 antialiased">
      <aside className="flex h-full w-56 flex-shrink-0 flex-col border-r border-zinc-800/80 bg-zinc-900/50 backdrop-blur-sm">
        <div className="flex flex-shrink-0 items-center gap-2 border-b border-zinc-800/80 px-5 py-5">
          <Activity className="text-indigo-400" size={22} strokeWidth={2} />
          <span className="text-lg font-semibold tracking-tight text-white">JobFit</span>
        </div>

        {user && (
          <div className="flex-shrink-0 border-b border-zinc-800/80 px-3 py-3">
            <div className="flex items-center gap-3 rounded-xl border border-zinc-800/80 bg-zinc-950/40 px-3 py-2.5">

              <span className="flex h-9 w-9 flex-shrink-0 items-center justify-center rounded-full bg-indigo-600/90 text-xs font-semibold text-white shadow-sm shadow-indigo-900/40">
                {initial}
              </span>
              <div className="min-w-0 flex-1">

                <p className="truncate text-[13px] font-medium text-zinc-100">

                  {user.name?.trim() || '사용자'}

                </p>
                <p className="truncate text-[11px] text-zinc-500">{user.email}</p>
                <p className="mt-1 text-[10px] font-medium uppercase tracking-wide text-emerald-500/90">
                  로그인됨
                </p>
              </div>
            </div>
          </div>
        )}

        <nav className="min-h-0 flex-1 space-y-0.5 overflow-y-auto px-2 py-4">
          {NAV.map(({ to, icon: Icon, label }) => (
            <NavLink
              key={to}
              to={to}
              className={({ isActive }) =>
                `flex items-center gap-3 rounded-xl px-3 py-2.5 text-[13px] font-medium transition-all duration-200 ${
                  isActive
                    ? 'bg-indigo-600 text-white shadow-md shadow-indigo-600/20'
                    : 'text-zinc-400 hover:bg-zinc-800/80 hover:text-white'
                }`
              }
            >
              <Icon size={17} strokeWidth={2} />
              {label}
            </NavLink>
          ))}
        </nav>

        <div className="flex-shrink-0 border-t border-zinc-800/80 p-3">
          <button
            type="button"
            onClick={handleLogout}
            className="flex w-full items-center gap-2 rounded-xl px-3 py-2.5 text-[13px] font-medium text-zinc-500 transition-colors hover:bg-zinc-800/80 hover:text-zinc-200"
          >
            <LogOut size={17} strokeWidth={2} />
            로그아웃
          </button>
        </div>
      </aside>

      <main className="min-h-0 flex-1 overflow-y-auto p-6 md:p-8">{children}</main>
    </div>
  )
}
