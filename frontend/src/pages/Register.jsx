import { useState } from 'react'
import { useNavigate, Navigate } from 'react-router-dom'
import api from '../api'
import SkillInput from '../components/SkillInput'
import CategoryInput from '../components/CategoryInput'
import AuthShell from '../components/AuthShell'
import { formatApiError } from '../utils/apiError'
import { useAuth } from '../context/AuthContext'

const FIELDS = [
  { key: 'name', label: '이름 (닉네임)', type: 'text' },
  { key: 'email', label: '이메일', type: 'email' },
  { key: 'password', label: '비밀번호', type: 'password', hint: '8자 이상', minLength: 8 },
]

export default function Register() {
  const navigate = useNavigate()
  const { ready, isAuthenticated } = useAuth()
  const [form, setForm] = useState({ name: '', email: '', password: '', skills: [], target_category: '' })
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
    <AuthShell tab="register" title="계정 만들기" sub="희망 직군과 보유 스킬은 나중에 마이페이지에서 바꿀 수 있습니다.">
      <form onSubmit={submit} className="space-y-4">
        {FIELDS.map(({ key, label, type, hint, minLength }) => (
          <div key={key}>
            <label htmlFor={`reg-${key}`} className="label">
              {label} {hint && <span className="font-normal text-muted">({hint})</span>}
            </label>
            <input
              id={`reg-${key}`}
              type={type}
              className="field"
              value={form[key]}
              onChange={(e) => setForm({ ...form, [key]: e.target.value })}
              minLength={minLength}
              required
            />
          </div>
        ))}
        <div>
          <label htmlFor="reg-category" className="label">
            희망 직군 <span className="font-normal text-muted">(선택)</span>
          </label>
          <CategoryInput
            id="reg-category"
            value={form.target_category}
            onChange={(v) => setForm({ ...form, target_category: v })}
          />
        </div>
        <div>
          <label htmlFor="reg-skills" className="label">
            보유 스킬 <span className="font-normal text-muted">(선택)</span>
          </label>
          <SkillInput
            id="reg-skills"
            value={form.skills}
            onChange={(skills) => setForm({ ...form, skills })}
            placeholder="예: Python, React — 입력 후 Enter"
            presetsEnabled={false}
          />
        </div>
        {error && (
          <p role="alert" className="whitespace-pre-wrap break-words rounded-lg bg-miss-soft px-3 py-2 text-xs leading-relaxed text-miss-text">
            {error}
          </p>
        )}
        <button type="submit" disabled={loading} className="btn-primary h-12 w-full text-[15px]">
          {loading ? '처리 중…' : '회원가입'}
        </button>
      </form>
    </AuthShell>
  )
}
