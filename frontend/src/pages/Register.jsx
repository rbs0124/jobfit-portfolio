import { useState } from 'react'
import { useNavigate, Link, Navigate } from 'react-router-dom'
import { Activity } from 'lucide-react'
import api from '../api'
import SkillInput from '../components/SkillInput'
import CategoryInput from '../components/CategoryInput'
import { formatApiError } from '../utils/apiError'
import { useAuth } from '../context/AuthContext'

export default function Register() {
  const navigate = useNavigate()
  const { ready, isAuthenticated } = useAuth()
  const [form, setForm] = useState({
    name: '',
    email: '',
    password: '',
    skills: [],
    target_category: '',
  })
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
      await api.post('/auth/register', {
        name: form.name,
        email: form.email,
        password: form.password,
        skills: form.skills,
        target_category: form.target_category || null,
      })
      navigate('/login')
    } catch (err) {
      setError(formatApiError(err))
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="min-h-screen bg-gray-950 flex items-center justify-center">
      <div className="w-full max-w-md">
        <div className="flex flex-col items-center mb-8">
          <div className="flex items-center gap-2 mb-2">
            <Activity className="text-indigo-400" size={32} />
            <span className="text-3xl font-bold text-white">JobFit</span>
          </div>
          <p className="text-gray-400 text-sm">새 계정 만들기</p>
        </div>

        <form onSubmit={submit} className="bg-gray-900 border border-gray-800 rounded-xl p-6 space-y-4">
          {[
            { key: 'name', label: '이름 (닉네임)', type: 'text' },
            { key: 'email', label: '이메일', type: 'email' },
            { key: 'password', label: '비밀번호', type: 'password' },
          ].map(({ key, label, type }) => (
            <div key={key}>
              <label className="block text-xs text-gray-400 mb-1">{label}</label>
              <input
                type={type}
                className="w-full bg-gray-800 border border-gray-700 rounded-lg px-3 py-2 text-sm text-white focus:outline-none focus:border-indigo-500"
                value={form[key]}
                onChange={(e) => setForm({ ...form, [key]: e.target.value })}
                required
              />
            </div>
          ))}
          <div>
            <label className="block text-xs text-gray-400 mb-1">희망 직군 (선택 · 동료 스택 비교용)</label>
            <CategoryInput
              value={form.target_category}
              onChange={(v) => setForm({ ...form, target_category: v })}
            />
          </div>
          <div>
            <label className="block text-xs text-gray-400 mb-1">보유 스킬 (선택)</label>
            <SkillInput
              value={form.skills}
              onChange={(skills) => setForm({ ...form, skills })}
              placeholder="예: Python, React — 입력 후 Enter"
              presetsEnabled={false}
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
            {loading ? '처리 중...' : '회원가입'}
          </button>
          <p className="text-center text-xs text-gray-500">
            이미 계정이 있으신가요?{' '}
            <Link to="/login" className="text-indigo-400 hover:underline">로그인</Link>
          </p>
        </form>
      </div>
    </div>
  )
}
