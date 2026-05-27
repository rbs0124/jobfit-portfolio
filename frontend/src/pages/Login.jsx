import { useState } from 'react'
import { useNavigate, Link, Navigate } from 'react-router-dom'
import { Activity } from 'lucide-react'
import api from '../api'
import { useAuth } from '../context/AuthContext'
import { formatApiError } from '../utils/apiError'

export default function Login() {
  const navigate = useNavigate()
  const { isAuthenticated, ready, refresh } = useAuth()
  const [form, setForm] = useState({ email: '', password: '' })
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)

  if (!ready) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-gray-950 text-sm text-gray-400">
        로딩 중…
      </div>
    )
  }

  if (isAuthenticated) {
    return <Navigate to="/match" replace />
  }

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
    <div className="min-h-screen bg-gray-950 flex items-center justify-center">
      <div className="w-full max-w-sm">
        <div className="flex flex-col items-center mb-8">
          <div className="flex items-center gap-2 mb-2">
            <Activity className="text-indigo-400" size={32} />
            <span className="text-3xl font-bold text-white">JobFit</span>
          </div>
          <p className="text-gray-400 text-sm">스킬 기반 채용 공고 매칭</p>
        </div>

        <form onSubmit={submit} className="bg-gray-900 border border-gray-800 rounded-xl p-6 space-y-4">
          <div>
            <label className="block text-xs text-gray-400 mb-1">이메일</label>
            <input
              type="email"
              className="w-full bg-gray-800 border border-gray-700 rounded-lg px-3 py-2 text-sm text-white focus:outline-none focus:border-indigo-500"
              value={form.email}
              onChange={(e) => setForm({ ...form, email: e.target.value })}
              required
            />
          </div>
          <div>
            <label className="block text-xs text-gray-400 mb-1">비밀번호</label>
            <input
              type="password"
              className="w-full bg-gray-800 border border-gray-700 rounded-lg px-3 py-2 text-sm text-white focus:outline-none focus:border-indigo-500"
              value={form.password}
              onChange={(e) => setForm({ ...form, password: e.target.value })}
              required
            />
          </div>
          {error && (
            <p className="whitespace-pre-wrap break-words rounded-lg border border-red-900/50 bg-red-950/25 px-3 py-2 text-xs leading-relaxed text-red-300">
              {error}
            </p>
          )}
          <button
            type="submit"
            disabled={loading}
            className="w-full py-2 bg-indigo-600 rounded-lg text-sm font-medium hover:bg-indigo-500 disabled:opacity-50 transition-colors"
          >
            {loading ? '로그인 중...' : '로그인'}
          </button>
          <p className="text-center text-xs text-gray-500">
            계정이 없으신가요?{' '}
            <Link to="/register" className="text-indigo-400 hover:underline">회원가입</Link>
          </p>
        </form>
      </div>
    </div>
  )
}
