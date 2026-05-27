import { useEffect, useState } from 'react'
import { User, Save, AlertCircle, Check } from 'lucide-react'
import api from '../api'
import { useAuth } from '../context/AuthContext'
import SkillInput from '../components/SkillInput'
import CategoryInput from '../components/CategoryInput'

export default function MyPage() {
  const { user, refresh } = useAuth()
  const [name, setName] = useState('')
  const [category, setCategory] = useState('')
  const [skills, setSkills] = useState([])
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const [ok, setOk] = useState('')

  useEffect(() => {
    if (user) {
      setName(user.name || '')
      setCategory(user.target_category || '')
      setSkills(Array.isArray(user.skills) ? [...user.skills] : [])
    }
  }, [user])

  const save = async (e) => {
    e?.preventDefault?.()
    setError('')
    setOk('')
    setSaving(true)
    try {
      await api.patch('/auth/me', {
        name: name.trim() || null,
        target_category: category || null,
        skills,
      })
      await refresh()
      setOk('저장했습니다.')
      setTimeout(() => setOk(''), 3200)
    } catch (err) {
      const d = err.response?.data?.detail
      setError(typeof d === 'string' ? d : '저장에 실패했습니다.')
    } finally {
      setSaving(false)
    }
  }

  if (!user) {
    return (
      <div className="flex min-h-[40vh] items-center justify-center text-sm text-zinc-500">
        프로필을 불러오는 중…
      </div>
    )
  }

  return (
    <div className="mx-auto max-w-2xl space-y-8">
      <div>
        <p className="text-[11px] font-semibold uppercase tracking-[0.14em] text-zinc-500">계정</p>
        <h1 className="mt-1 flex flex-wrap items-center gap-3 text-2xl font-semibold tracking-tight text-white">
          <span className="flex h-10 w-10 items-center justify-center rounded-2xl bg-gradient-to-br from-indigo-500 to-violet-600 shadow-md shadow-indigo-900/25">
            <User size={20} className="text-white" strokeWidth={2} />
          </span>
          마이페이지
        </h1>
        <p className="mt-2 max-w-prose text-sm text-zinc-400">
          이름·희망 직군·보유 스킬을 수정하면 멘토 분석과 동료 풀 비교에 반영됩니다.
        </p>
      </div>

      <form
        onSubmit={save}
        className="space-y-6 rounded-2xl border border-zinc-800/90 bg-zinc-900/40 p-6 shadow-sm"
      >
        <div>
          <label className="mb-1 block text-xs font-medium text-zinc-400">이메일</label>
          <p className="rounded-xl border border-zinc-800 bg-zinc-950/50 px-3 py-2.5 text-sm text-zinc-300">
            {user.email}
          </p>
          <p className="mt-1 text-[11px] text-zinc-600">변경은 나중에 별도 기능으로 연결할 수 있습니다.</p>
        </div>

        <div>
          <label className="mb-1 block text-xs font-medium text-zinc-400">이름 (닉네임)</label>
          <input
            type="text"
            value={name}
            onChange={(e) => setName(e.target.value)}
            className="w-full rounded-xl border border-zinc-700 bg-zinc-950/60 px-3 py-2.5 text-sm text-white placeholder-zinc-600 focus:border-indigo-500 focus:outline-none"
            placeholder="표시 이름"
          />
        </div>

        <div>
          <label className="mb-1 block text-xs font-medium text-zinc-400">희망 직군 · 동료 비교 기준</label>
          <CategoryInput value={category} onChange={setCategory} />
        </div>

        <div>
          <label className="mb-1 block text-xs font-medium text-zinc-400">보유 스킬 (프로필·Neo4j 동기화)</label>
          <SkillInput
            value={skills}
            onChange={setSkills}
            placeholder="스킬 입력 후 Enter"
          />
        </div>

        {error && (
          <p className="flex items-center gap-2 text-sm text-red-400">
            <AlertCircle size={16} className="flex-shrink-0" /> {error}
          </p>
        )}
        {ok && (
          <p className="flex items-center gap-2 text-sm text-emerald-400">
            <Check size={16} className="flex-shrink-0" /> {ok}
          </p>
        )}

        <button
          type="submit"
          disabled={saving}
          className="inline-flex w-full items-center justify-center gap-2 rounded-xl bg-indigo-600 py-3 text-sm font-semibold text-white shadow-sm transition hover:bg-indigo-500 disabled:opacity-45 sm:w-auto sm:px-8"
        >
          <Save size={17} strokeWidth={2} />
          {saving ? '저장 중…' : '프로필 저장'}
        </button>
      </form>
    </div>
  )
}
