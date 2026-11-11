import { useState } from 'react'
import { AlertCircle, Check } from 'lucide-react'
import api from '../api'
import { useAuth } from '../context/AuthContext'
import SkillInput from '../components/SkillInput'
import { CATEGORIES } from '../categories'

export default function MyPage() {
  const { user, refresh } = useAuth()
  const [name, setName] = useState(user?.name || '')
  const [category, setCategory] = useState(user?.target_category || '')
  const [skills, setSkills] = useState(() => (Array.isArray(user?.skills) ? [...user.skills] : []))
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const [ok, setOk] = useState('')

  const reset = () => {
    setName(user?.name || '')
    setCategory(user?.target_category || '')
    setSkills(Array.isArray(user?.skills) ? [...user.skills] : [])
  }

  const save = async (e) => {
    e.preventDefault()
    setError('')
    setOk('')
    setSaving(true)
    try {
      const { data } = await api.patch('/auth/me', { name: name.trim() || null, target_category: category || null, skills })
      if (Array.isArray(data?.skills)) setSkills(data.skills) // 서버가 정규화한 이름(k8s → Kubernetes)으로 바로 표시
      await refresh()
      setOk('저장했습니다. 다른 화면에도 바로 반영됩니다.')
      setTimeout(() => setOk(''), 3200)
    } catch (err) {
      const d = err.response?.data?.detail
      setError(typeof d === 'string' ? d : '저장에 실패했습니다.')
    } finally {
      setSaving(false)
    }
  }

  if (!user) return <p className="py-20 text-center text-sm text-muted">프로필을 불러오는 중…</p>

  const segClass = (on) =>
    `h-10 rounded-[10px] border px-4 text-sm font-medium transition-colors ${
      on ? 'border-ink bg-ink text-white' : 'border-line-strong bg-surface text-body hover:bg-soft'
    }`

  return (
    <div className="mx-auto max-w-[760px] space-y-7">
      <header className="space-y-2">
        <p className="eyebrow">마이페이지</p>
        <h1 className="page-title">내 프로필</h1>
        <p className="page-sub">여기 저장한 직군과 스킬이 공고 매칭, 멘토 분석, 기업 분석에 자동으로 채워집니다.</p>
      </header>

      <form onSubmit={save} className="card space-y-6 p-7">
        <div className="flex flex-wrap gap-4">
          <div className="min-w-[240px] flex-1">
            <label htmlFor="me-email" className="label">이메일</label>
            <input id="me-email" type="email" className="field bg-canvas text-body" value={user.email} readOnly />
            <p className="mt-1.5 text-xs text-muted">이메일은 변경할 수 없습니다.</p>
          </div>
          <div className="min-w-[240px] flex-1">
            <label htmlFor="me-name" className="label">이름 (닉네임)</label>
            <input id="me-name" type="text" className="field" value={name} onChange={(e) => setName(e.target.value)} placeholder="표시 이름" />
          </div>
        </div>

        <fieldset>
          <legend className="label">희망 직군</legend>
          <div className="flex flex-wrap gap-2">
            {CATEGORIES.map((c) => (
              <button
                key={c}
                type="button"
                aria-pressed={category === c}
                onClick={() => setCategory(category === c ? '' : c)}
                className={segClass(category === c)}
              >
                {c}
              </button>
            ))}
          </div>
          <p className="mt-1.5 text-xs text-muted">멘토 분석에서 같은 직군 지원자와 비교하는 기준입니다. 다시 누르면 선택이 풀립니다.</p>
        </fieldset>

        <div>
          <label htmlFor="me-skills" className="label">보유 스킬</label>
          <SkillInput id="me-skills" value={skills} onChange={setSkills} />
          <p className="mt-1.5 text-xs text-muted">&quot;파이썬&quot;처럼 한글로 입력해도 표준 스킬명으로 맞춰 저장합니다.</p>
        </div>

        {error && (
          <p role="alert" className="flex items-center gap-2 text-sm text-miss-text">
            <AlertCircle size={16} aria-hidden="true" /> {error}
          </p>
        )}
        {ok && (
          <p role="status" className="flex items-center gap-2 text-sm text-ok">
            <Check size={16} aria-hidden="true" /> {ok}
          </p>
        )}

        <div className="flex justify-end gap-2 border-t border-[#eef1f5] pt-5">
          <button type="button" onClick={reset} className="btn-secondary">되돌리기</button>
          <button type="submit" disabled={saving} className="btn-primary min-w-[140px]">
            {saving ? '저장 중…' : '프로필 저장'}
          </button>
        </div>
      </form>
    </div>
  )
}
