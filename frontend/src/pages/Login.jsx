import { useState } from 'react'
import { useNavigate, Navigate } from 'react-router-dom'
import api from '../api'
import { useAuth } from '../context/AuthContext'
import { formatApiError } from '../utils/apiError'
import AuthShell from '../components/AuthShell'

export default function Login() {
  const navigate = useNavigate()
  const { isAuthenticated, ready, refresh } = useAuth()
  const [form, setForm] = useState({ email: '', password: '' })
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)

  if (!ready) {
    return <div className="flex min-h-screen items-center justify-center text-sm text-muted">로딩 중…</div>
  }
  if (isAuthenticated) return <Navigate to="/match" replace />

  const submit = async (e) => {
    e.preventDefault()
    setError('')
    setLoading(true)
    try {
      const { data } = await api.post('/auth/login', form)
      localStorage.setItem('token', data.access_token)
      await refresh()
      navigate('/match', { replace: true })
    } catch (err) {
      setError(formatApiError(err))
    } finally {
      setLoading(false)
    }
  }

  return (
    <AuthShell tab="login" title="다시 오신 걸 환영합니다" sub="저장한 스킬과 희망 직군이 그대로 이어집니다.">
      <form onSubmit={submit} className="space-y-4">
        <div>
          <label htmlFor="email" className="label">이메일</label>
          <input
            id="email"
            type="email"
            className="field h-12"
            placeholder="you@example.com"
            value={form.email}
            onChange={(e) => setForm({ ...form, email: e.target.value })}
            required
          />
        </div>
        <div>
          <label htmlFor="password" className="label">비밀번호</label>
          <input
            id="password"
            type="password"
            className="field h-12"
            value={form.password}
            onChange={(e) => setForm({ ...form, password: e.target.value })}
            required
          />
        </div>
        {error && (
          <p role="alert" className="whitespace-pre-wrap break-words rounded-lg bg-miss-soft px-3 py-2 text-xs leading-relaxed text-miss-text">
            {error}
          </p>
        )}
        <button type="submit" disabled={loading} className="btn-primary mt-2 h-12 w-full text-[15px]">
          {loading ? '로그인 중…' : '로그인'}
        </button>
      </form>
    </AuthShell>
  )
}
